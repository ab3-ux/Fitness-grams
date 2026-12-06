#!/usr/bin/env python3
"""Create storefront compositions for SumUp product images."""

import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image, ImageOps, UnidentifiedImageError


DEFAULT_ASSETS_DIR = Path("assets/catalogue-produits")
PROCESSING_VERSION = "v1"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
SUMUP_IMAGE_HOST = "images.sumup.com"


class CatalogImageError(ValueError):
    """Raised when a product image cannot safely be processed."""


def is_sumup_image_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname is not None
            and parsed.hostname.casefold() == SUMUP_IMAGE_HOST
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


class SumUpRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        if not is_sumup_image_url(new_url):
            raise CatalogImageError("l’image SumUp redirige vers une adresse non autorisée")
        return super().redirect_request(
            request, file_pointer, code, message, headers, new_url
        )


def sumup_source_url(product, asset_prefix):
    if not isinstance(product.get("sumupItemId"), str) or not product["sumupItemId"].strip():
        return None

    candidates = [product.get("image")]
    images = product.get("images")
    if isinstance(images, list):
        candidates.extend(images)

    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        candidate = candidate.strip()
        if candidate.startswith(f"{asset_prefix}/"):
            continue
        if not is_sumup_image_url(candidate):
            raise CatalogImageError(
                f"URL d’image SumUp non prise en charge: {candidate}"
            )
        return candidate

    if product.get("visibleOnline") is True:
        raise CatalogImageError(
            f"image SumUp manquante pour l’article « {product.get('name', '')} »"
        )
    return None


def fetch_sumup_image(url):
    request = Request(
        url,
        headers={"User-Agent": "Fitness-Grams catalog image processor"},
    )
    opener = build_opener(SumUpRedirectHandler)
    try:
        with opener.open(request, timeout=30) as response:
            if not is_sumup_image_url(response.geturl()):
                raise CatalogImageError(
                    "l’image SumUp a été redirigée vers une adresse non autorisée"
                )
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
            if not content_type.casefold().startswith("image/"):
                raise CatalogImageError(f"la source SumUp n’est pas une image: {url}")
            data = response.read(MAX_IMAGE_BYTES + 1)
    except (HTTPError, URLError, TimeoutError) as error:
        raise CatalogImageError(f"téléchargement de l’image SumUp échoué: {url}") from error

    if len(data) > MAX_IMAGE_BYTES:
        raise CatalogImageError(f"image SumUp trop volumineuse: {url}")
    if not data:
        raise CatalogImageError(f"image SumUp vide: {url}")
    return data


def compose_product_image(source_url, background, session, remover):
    image_data = fetch_sumup_image(source_url)
    try:
        with Image.open(io.BytesIO(image_data)) as source_image:
            source_image.load()
            foreground = remover(
                source_image.convert("RGBA"),
                session=session,
                alpha_matting=True,
                alpha_matting_foreground_threshold=240,
                alpha_matting_background_threshold=10,
                alpha_matting_erode_size=10,
            ).convert("RGBA")
    except (UnidentifiedImageError, OSError) as error:
        raise CatalogImageError(f"image SumUp illisible: {source_url}") from error

    alpha = foreground.getchannel("A")
    bounds = alpha.point(lambda value: 255 if value > 8 else 0).getbbox()
    if bounds is None:
        raise CatalogImageError(f"aucun produit détecté dans l’image SumUp: {source_url}")

    foreground = foreground.crop(bounds)
    side = max(background.size)
    canvas = ImageOps.fit(
        background.convert("RGB"),
        (side, side),
        method=Image.Resampling.LANCZOS,
    ).convert("RGBA")
    max_height = round(side * 0.62)
    max_width = round(side * 0.64)
    scale = min(max_height / foreground.height, max_width / foreground.width)
    foreground = foreground.resize(
        (
            max(1, round(foreground.width * scale)),
            max(1, round(foreground.height * scale)),
        ),
        Image.Resampling.LANCZOS,
    )
    x = (side - foreground.width) // 2
    y = side - foreground.height - round(side * 0.17)
    canvas.alpha_composite(foreground, (x, y))
    return canvas.convert("RGB")


def write_webp(image, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            image.save(temporary_file, format="WEBP", quality=95, method=6)
        os.replace(temporary_path, destination)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def validate_existing_image(path, expected_size):
    try:
        with Image.open(path) as image:
            image.load()
            if image.format != "WEBP" or image.size != expected_size:
                raise CatalogImageError(f"composition générée invalide: {path}")
    except (UnidentifiedImageError, OSError) as error:
        raise CatalogImageError(f"composition générée illisible: {path}") from error


def write_catalog(catalog, path):
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(catalog, temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
        json.loads(temporary_path.read_text(encoding="utf-8"))
        os.replace(temporary_path, path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def process_catalog(
    catalog_path,
    background_path,
    assets_dir=DEFAULT_ASSETS_DIR,
    asset_prefix=DEFAULT_ASSETS_DIR.as_posix(),
    image_processor=None,
):
    prefix = PurePosixPath(asset_prefix)
    if prefix.is_absolute() or ".." in prefix.parts or not prefix.parts:
        raise CatalogImageError("le préfixe d’images doit rester dans le dépôt")

    try:
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise CatalogImageError("impossible de lire le catalogue") from error
    if not isinstance(catalog, list) or not all(isinstance(item, dict) for item in catalog):
        raise CatalogImageError("le catalogue doit contenir un tableau d’articles")

    try:
        with Image.open(background_path) as source_background:
            source_background.load()
            background = source_background.convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise CatalogImageError("impossible de lire fondproduit.png") from error

    side = max(background.size)
    expected_size = (side, side)
    assets_dir.mkdir(parents=True, exist_ok=True)
    session = None
    if image_processor is None:
        from rembg import new_session, remove

        image_processor = lambda url, image, destination, model: write_webp(
            compose_product_image(url, image, model, remove), destination
        )
        create_session = new_session
    else:
        create_session = None

    generated_by_source = {}
    generated_count = 0
    reused_count = 0
    for product in catalog:
        if product.get("visibleOnline") is not True:
            current_image = product.get("image")
            images = product.get("images")
            if (
                isinstance(current_image, str)
                and current_image.startswith(f"{prefix.as_posix()}/")
                and isinstance(images, list)
            ):
                original_image = next(
                    (image for image in images if is_sumup_image_url(image)),
                    None,
                )
                if original_image:
                    product["image"] = original_image
            continue
        source_url = sumup_source_url(product, prefix.as_posix())
        if not source_url:
            continue
        asset_name = (
            f"sumup-{PROCESSING_VERSION}-"
            f"{hashlib.sha256(source_url.encode('utf-8')).hexdigest()[:24]}.webp"
        )
        destination = assets_dir / asset_name
        relative_image = f"{prefix.as_posix()}/{asset_name}"
        if source_url not in generated_by_source:
            if destination.exists():
                validate_existing_image(destination, expected_size)
                reused_count += 1
            else:
                if session is None and create_session is not None:
                    session = create_session("u2net")
                image_processor(source_url, background, destination, session)
                validate_existing_image(destination, expected_size)
                generated_count += 1
            generated_by_source[source_url] = relative_image
        product["image"] = generated_by_source[source_url]

    write_catalog(catalog, catalog_path)
    return len(generated_by_source), generated_count, reused_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        required=True,
        type=Path,
        help="chemin du JSON catalogue SumUp",
    )
    parser.add_argument(
        "--background",
        type=Path,
        default=Path("fondproduit.png"),
        help="arrière-plan Fitness-Grams",
    )
    parser.add_argument(
        "--assets-dir",
        type=Path,
        default=DEFAULT_ASSETS_DIR,
        help="dossier de sortie des compositions",
    )
    parser.add_argument(
        "--asset-prefix",
        default=DEFAULT_ASSETS_DIR.as_posix(),
        help="chemin relatif utilisé dans le catalogue",
    )
    args = parser.parse_args()

    try:
        unique_count, generated_count, reused_count = process_catalog(
            args.catalog,
            args.background,
            args.assets_dir,
            args.asset_prefix,
        )
    except (CatalogImageError, OSError, UnicodeError) as error:
        print(f"Traitement des images SumUp arrêté: {error}", file=sys.stderr)
        return 1

    print(
        f"Images catalogue validées: {unique_count} sources uniques, "
        f"{generated_count} compositions créées, "
        f"{reused_count} compositions réutilisées."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
