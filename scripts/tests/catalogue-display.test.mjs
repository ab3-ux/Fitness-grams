import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { URL } from "node:url";
import vm from "node:vm";

const catalogUrl = new URL("../../fitness-grams-produits-sumup.json", import.meta.url);
const scriptUrl = new URL("../../catalogue-sumup.js", import.meta.url);
const catalog = JSON.parse(await readFile(catalogUrl, "utf8"));
const source = await readFile(scriptUrl, "utf8");

class Element {
  constructor(tagName = "") {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.className = "";
    this.value = "";
    this.disabled = false;
    this.hidden = false;
    this._textContent = "";
    this.classList = {
      add: value => {
        this.className = `${this.className} ${value}`.trim();
      }
    };
  }

  set textContent(value) {
    this._textContent = String(value);
    this.children = [];
  }

  get textContent() {
    return this.children.length
      ? this.children.map(child => child.textContent).join("")
      : this._textContent;
  }

  append(...children) {
    for (const child of children) {
      this.children.push(typeof child === "string" ? new Element("#text", child) : child);
      if (this.tagName === "SELECT" && this.children.length === 1) {
        this.value = child.value;
      }
    }
  }

  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }

  addEventListener(name, callback) {
    this.listeners[name] = callback;
  }
}

function createDocument() {
  const elements = new Map();
  for (const id of [
    "categories",
    "products",
    "search",
    "sort",
    "result-count",
    "empty",
    "cart-items",
    "cart-count",
    "cart-total",
    "source-label",
    "demo-notice"
  ]) {
    elements.set(id, new Element());
  }
  elements.get("sort").value = "featured";

  return {
    baseURI: "https://ab3-ux.github.io/Fitness-grams/",
    currentScript: { src: "https://ab3-ux.github.io/Fitness-grams/catalogue-sumup.js" },
    readyState: "complete",
    head: new Element("head"),
    createElement: tagName => new Element(tagName),
    createTextNode: text => {
      const node = new Element("#text");
      node.textContent = text;
      return node;
    },
    getElementById: id => {
      if (!elements.has(id)) elements.set(id, new Element());
      return elements.get(id);
    }
  };
}

async function loadStorefront() {
  const document = createDocument();
  const context = {
    document,
    URL,
    localStorage: { getItem: () => null, setItem: () => {} },
    fetch: async () => ({ ok: true, json: async () => catalog }),
    products: [],
    category: "all",
    cart: [],
    renderCategories() {},
    render() {},
    renderCart() {}
  };
  vm.runInNewContext(
    `${source}\nglobalThis.audit = { buildProducts, variantAvailability, previewOnly };`,
    context,
    { filename: "catalogue-sumup.js" }
  );
  await new Promise(resolve => setImmediate(resolve));
  return { document, audit: context.audit };
}

test("renders all visible SumUp variants grouped into products with normalized categories", async () => {
  const { document, audit } = await loadStorefront();
  const products = audit.buildProducts(catalog);
  const visibleVariants = products.reduce((total, product) => total + product.variants.length, 0);
  const cards = document.getElementById("products").children;
  const renderedVariants = cards.reduce((total, card) => {
    const info = card.children[1];
    const selector = info.children.find(child => child.tagName === "SELECT");
    return total + (selector ? selector.children.length : 1);
  }, 0);

  assert.equal(audit.previewOnly, false);
  assert.equal(products.length, 42);
  assert.equal(visibleVariants, 52);
  assert.equal(cards.length, 42);
  assert.equal(renderedVariants, 52);
  assert.equal(document.getElementById("result-count").textContent, "42 produits");
  assert.equal(document.getElementById("categories").children.length, 7);
  assert.ok(products.some(product => product.category === "Performance / Proteins"));
  assert.ok(products.some(product => product.category === "Proteins / Performance"));
  assert.ok(products.every(product => !product.category.includes("||")));
  assert.ok(catalog.some(item => item.category === "Performance||Proteins"));
});

test("renders each SumUp card with a reusable local composition", async () => {
  const visibleRows = catalog.filter(item => item.visibleOnline);
  const { document, audit } = await loadStorefront();
  const products = audit.buildProducts(catalog);
  const cards = document.getElementById("products").children;
  const imageUrls = visibleRows.map(item => item.image);
  const uniqueImages = new Set(imageUrls);

  assert.equal(products.length, 42);
  assert.equal(cards.length, 42);
  assert.equal(visibleRows.length, 52);
  assert.equal(uniqueImages.size, 42);
  assert.ok(visibleRows.every(item => (
    typeof item.image === "string"
    && item.image.startsWith("assets/catalogue-produits/sumup-v1-")
    && item.images[0].startsWith("https://images.sumup.com/")
  )));

  for (const product of products) {
    assert.ok(product.compositedImage);
    assert.ok(product.image.startsWith("https://ab3-ux.github.io/Fitness-grams/assets/catalogue-produits/"));
    const fileUrl = new URL(product.image);
    const relativePath = fileUrl.pathname.replace(/^\/Fitness-grams\//, "");
    const bytes = await readFile(new URL(`../../${relativePath}`, import.meta.url));
    assert.equal(bytes.toString("ascii", 0, 4), "RIFF");
    assert.equal(bytes.toString("ascii", 8, 12), "WEBP");
  }

  const styles = document.head.children.map(element => element.textContent).join("");
  assert.match(styles, /\.picture\.picture-composited/);
  assert.match(styles, /\.grid \{ grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);/);
  assert.match(styles, /@media \(max-width: 520px\) \{\s*\.grid \{ grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);/);
  assert.match(styles, /@media \(max-width: 360px\) \{\s*\.grid \{ grid-template-columns: 1fr;/);
});

test("category and search filters continue to render the selected product groups", async () => {
  const { document } = await loadStorefront();
  const categories = document.getElementById("categories");
  const proteins = categories.children.find(
    button => button.textContent === "Performance / Proteins"
  );

  proteins.listeners.click();
  assert.equal(document.getElementById("products").children.length, 2);
  assert.equal(document.getElementById("result-count").textContent, "2 produits");

  const search = document.getElementById("search");
  search.value = "Clear Whey";
  search.oninput();
  assert.equal(document.getElementById("products").children.length, 1);
  assert.equal(document.getElementById("result-count").textContent, "1 produit");
});

test("zero quantity remains available when inventory tracking is disabled", async () => {
  const { audit } = await loadStorefront();
  const zeroQuantityVisible = catalog.filter(
    item => item.visibleOnline && item.quantity === 0 && !item.trackInventory
  );

  assert.equal(zeroQuantityVisible.length, 18);
  assert.ok(zeroQuantityVisible.every(item => (
    audit.variantAvailability(item).available
  )));
  const trackedZeroStock = audit.variantAvailability({
    trackInventory: true,
    quantity: 0
  });
  assert.equal(trackedZeroStock.available, false);
  assert.equal(trackedZeroStock.remaining, 0);
  assert.equal(trackedZeroStock.label, "Épuisé");
});
