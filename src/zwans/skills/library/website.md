---
when: make|build|create|design|redesign|write|develop|code|improve|redo|revamp|polish|restyle|style|set up|put together|need|want ... website|web site|webpage|web page|landing page|homepage|home page|portfolio|personal site
---
# A website that is ready to put online

Write four files, one Write call each: `index.html`, `styles.css`, `404.html`, `favicon.svg`.
Start from the ones below, which already work on a phone, for a keyboard and without
JavaScript. No framework, CDN or web font, so nothing else can go down.

**Only facts you were given go on the page.** A length, price, year, review, award, photo or
service that wasn't given is left out, not guessed. So is a promise: "24/7", "free quotes",
"fully insured", "years of experience". No "lorem ipsum".

## 1. index.html

Keep this structure and replace everything in CAPITALS with the real content. The h1 says what this place is and for whom, in
a few plain words. Each section has one h2. Cut any section you have no facts for.

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>NAME: WHAT IT IS, TOWN</title>
  <meta name="description" content="ONE FULL SENTENCE: WHAT, FOR WHOM, WHERE.">
  <meta property="og:title" content="NAME">
  <meta property="og:description" content="THE SAME SENTENCE.">
  <link rel="icon" href="favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <a class="skip" href="#main">Skip to content</a>
  <header>
    <strong>NAME</strong>
    <nav><a href="#prices">Prices</a> <a href="#visit">Visit</a></nav>
  </header>
  <main id="main">
    <section>
      <h1>WHAT IT IS, IN UNDER TEN WORDS</h1>
      <p>ONE OR TWO SENTENCES.</p>
      <p><a class="button" href="tel:+440000000000">Call 0000 000 0000</a></p>
    </section>
    <section id="prices">
      <h2>Prices</h2>
      <table>
        <tr><th scope="row">FIRST THING YOU SELL</th><td>£00</td></tr>
        <tr><th scope="row">SECOND THING YOU SELL</th><td>£00</td></tr>
      </table>
    </section>
    <section id="visit">
      <h2>Visit</h2>
      <p><a href="https://www.google.com/maps/search/?api=1&amp;query=STREET+TOWN">STREET, TOWN, POSTCODE</a></p>
      <table>
        <tr><th scope="row">MONDAY TO FRIDAY</th><td>0AM TO 0PM</td></tr>
      </table>
    </section>
  </main>
  <footer>
    <p>NAME, STREET, TOWN, POSTCODE</p>
    <p><a href="tel:+440000000000">PHONE</a> <a href="mailto:NAME@EXAMPLE">EMAIL</a></p>
  </footer>
</body>
</html>
```

Every `href="#x"` needs an `id="x"` on the page. No `href="#"`. An image needs `alt`, `width` and
`height`; with no photos, design without them.

## 2. styles.css

Copy all of it. It lays out the page above with no other classes. Then change the first line
to the colours that suit the subject.

```css
:root { --paper: #f6f1e7; --ink: #23201c; --accent: #9a3412; --line: #d8cdb9; }
:root { --display: ui-serif, Georgia, serif; --text: ui-sans-serif, system-ui, sans-serif; }
*, *::before, *::after { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink); font: 1.125rem/1.6 var(--text); overflow-wrap: break-word; }
header, main > section, footer { padding: 1.25rem max(1.25rem, (100% - 66rem) / 2); }
header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 0 2rem; }
header strong { font: 700 1.25rem var(--display); }
nav { display: flex; flex-wrap: wrap; gap: 0 1.5rem; }
nav a, footer a { display: inline-flex; align-items: center; min-height: 44px; }
main > section { padding-block: 3rem; border-top: 1px solid var(--line); }
main > section:first-child { padding-block: clamp(3.5rem, 11vw, 8rem); border: 0; }
h1, h2 { margin: 0 0 1.25rem; font-family: var(--display); font-weight: 600; text-wrap: balance; }
h1 { max-width: 16ch; font-size: clamp(2.5rem, 1.5rem + 5vw, 5.25rem); line-height: 1.03; letter-spacing: -0.02em; }
h2 { font-size: clamp(1.6rem, 1.3rem + 1.2vw, 2.25rem); line-height: 1.15; }
p, li { max-width: 60ch; } p { margin: 0 0 1rem; }
section:first-child p { font-size: 1.3rem; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 0.8rem 0; border-bottom: 1px solid var(--line); text-align: left; font-weight: 400; vertical-align: top; }
td:last-child { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
a { color: var(--accent); text-underline-offset: 0.2em; }
.button { display: inline-flex; align-items: center; min-height: 48px; padding: 0 1.5rem; background: var(--accent); color: #fff; text-decoration: none; font-weight: 600; }
footer { padding-block: 2.5rem; background: var(--ink); color: var(--paper); } footer a { color: inherit; margin-right: 1.5rem; }
img, svg { max-width: 100%; height: auto; }
:focus-visible { outline: 3px solid currentColor; outline-offset: 3px; }
.skip { position: absolute; left: -999px; } .skip:focus { left: 1rem; top: 1rem; }
@media (min-width: 50rem) {
  main > section + section { display: grid; grid-template-columns: 1fr 2fr; column-gap: 3rem; align-content: start; }
  main > section + section > * { grid-column: 2; } main > section + section > h2 { grid-column: 1; grid-row: 1 / span 20; }
}
```

Colours that read well together. Take the nearest to the subject, or make your own as dark as
these:

| For | --paper | --ink | --accent | --line |
|---|---|---|---|---|
| Food, craft, old things | `#f6f1e7` | `#23201c` | `#9a3412` | `#d8cdb9` |
| Garden, health, outdoors | `#eef2e6` | `#1c2a1e` | `#2f6b2f` | `#cbd6bd` |
| Industry, machines, city | `#eceae6` | `#1a1c1e` | `#b3261e` | `#cbc7bf` |
| Water, travel, calm | `#eaf0f3` | `#14242e` | `#1b5e7d` | `#c4d3db` |
| Night, film, bold | `#17151a` | `#f3eee6` | `#f0a24a` | `#3a3540` |

With the last row, set the button's `color` to `#17151a`.

## 3. The two small files

`404.html`, all of it:

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Page not found: NAME</title>
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <main><section><h1>That page isn't here</h1><p><a href="index.html">Go to the front page</a></p></section></main>
</body>
</html>
```

`favicon.svg`:
`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="#9a3412"/><text x="16" y="23" font-family="Georgia,serif" font-size="20" font-weight="700" fill="#fff" text-anchor="middle">N</text></svg>`

## 4. Before you finish

- [ ] All four files are written, and no word in CAPITALS from above is left
- [ ] Every fact given is there, and none that wasn't
- [ ] One thing is this place's own: a fact set very large, a drawn mark, a turn of phrase. Not
  a gradient, emoji, "Welcome to" or three identical cards.

Tell the user what is still theirs to add. To put it online, GitHub Pages, Cloudflare Pages
and Netlify host a folder of files free, with HTTPS.

More: [web.dev: Learn Design](https://web.dev/learn/design),
[WCAG quick reference](https://www.w3.org/WAI/WCAG22/quickref/),
[Every Layout](https://every-layout.dev/).
