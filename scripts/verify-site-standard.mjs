import fs from "node:fs";
import path from "node:path";

function hasCssRule(css, requiredRule) {
  const [, selector, declarations] = requiredRule.match(/^([^{}]+)\{([^{}]+)\}$/);
  const normalize = value => value.trim().replace(/\s*:\s*/, ":");
  const required = declarations.split(";").filter(Boolean).map(normalize);
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  return [...withoutComments.matchAll(/([^{}]+)\{([^{}]*)\}/g)].some(([, selectors, body]) => {
    const matchesSelector = selectors.split(",").some(item => item.trim() === selector);
    const actual = body.split(";").filter(Boolean).map(normalize);
    return matchesSelector && required.every(declaration => actual.includes(declaration));
  });
}

const root = process.cwd();
const standard = JSON.parse(fs.readFileSync(path.join(root, "site-standard.json"), "utf8"));
const failures = [];

for (const page of standard.protectedPages) {
  const file = path.join(root, page);
  if (!fs.existsSync(file)) {
    failures.push(`${page}: missing protected page`);
    continue;
  }
  const html = fs.readFileSync(file, "utf8");
  const start = html.indexOf('<header class="site-header">');
  const end = html.indexOf("</header>", start);
  const header = start >= 0 && end >= 0 ? html.slice(start, end) : "";
  if (!header) {
    failures.push(`${page}: site header missing`);
    continue;
  }
  if (standard.wordmarkHomeRequired && !header.includes("Winston Pickett home")) {
    failures.push(`${page}: Home wordmark missing`);
  }
  if (standard.contactRequired && !header.includes("contact-link")) {
    failures.push(`${page}: Contact action missing`);
  }
  for (const item of standard.navigation) {
    if (!header.includes(`>${item.label}<`)) {
      failures.push(`${page}: navigation missing ${item.label}`);
    }
  }
}

const home = fs.readFileSync(path.join(root, "index.html"), "utf8");
const cssMatch = home.match(/href="(\/_next\/static\/chunks\/[^"]+\.css)"/);
if (!cssMatch) {
  failures.push("index.html: stylesheet reference missing");
} else {
  const cssFile = path.join(root, cssMatch[1].slice(1));
  if (!fs.existsSync(cssFile)) failures.push(`${cssMatch[1]}: stylesheet missing`);
  else {
    const css = fs.readFileSync(cssFile, "utf8");
    for (const rule of [
      `.insights-page .site-header{height:${standard.desktop.headerHeight}}`
    ]) {
      if (!hasCssRule(css, rule)) failures.push(`stylesheet: locked rule changed or missing: ${rule}`);
    }
  }
}

const compactStyleId = standard.homepageLayout.styleId;
const compactStyle = home.match(new RegExp(`<style id="${compactStyleId}">([\\s\\S]*?)</style>`));
if (!compactStyle) {
  failures.push(`index.html: active homepage layout style missing: ${compactStyleId}`);
} else {
  for (const rule of [
    `.home-page .site-header{height:${standard.desktop.homepageHeaderHeight}}`,
    `.home-page .hero{min-height:${standard.desktop.homepageHeroMinimumHeight}}`,
    `.home-page .scenario-visual{min-height:${standard.desktop.homepageHeroMinimumHeight}}`
  ]) {
    if (!hasCssRule(compactStyle[1], rule)) failures.push(`homepage layout: required rule changed or missing: ${rule}`);
  }
}
if (standard.homepageLayout.aboutBeforeArticleArchive) {
  const aboutPosition = home.indexOf('id="about"');
  const articlesPosition = home.indexOf('id="articles"');
  if (aboutPosition < 0 || articlesPosition < 0 || aboutPosition > articlesPosition) {
    failures.push("index.html: About must appear before the article archive");
  }
}

const research = fs.readFileSync(path.join(root, "research-lab/index.html"), "utf8");
if (!research.includes("Compact desktop layout")) {
  failures.push("research-lab/index.html: compact Research Lab standard missing");
}

if (failures.length) {
  console.error("Published site standard failed:\n" + failures.map(item => `- ${item}`).join("\n"));
  process.exit(1);
}
console.log(`Published site standard verified across ${standard.protectedPages.length} pages.`);


