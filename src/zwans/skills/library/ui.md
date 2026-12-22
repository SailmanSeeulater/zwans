# A screen people can use without thinking

Do the job that was asked, and nothing beside it. Every extra option, hint or saved setting is
one more thing to break. Short, plain code that works beats clever code.

In a project that already has components, colours or a style, use those and skip section 1.

Unless the project says otherwise, write one HTML file made of three parts, in this order.

## 1. The top: copy all of it

Change the title, and nothing else until the page works. It handles dark mode, phones and the
keyboard for everything below, so don't shorten it or write your own.

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TITLE</title>
<style>
:root { color-scheme: light dark;
  --bg: light-dark(#f7f5f0, #161514); --panel: light-dark(#ffffff, #211f1d);
  --ink: light-dark(#1f1d1a, #f2eee8); --soft: light-dark(#5a554d, #b5aea4);
  --line: light-dark(#d9d3c8, #3d3935); --accent: light-dark(#1c5d4a, #86d3b7);
  --on-accent: light-dark(#ffffff, #0f231c); --bad: light-dark(#a3261b, #ffa196); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; padding: 24px 16px 64px; background: var(--bg); color: var(--ink); font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 32rem; margin: 0 auto; }
h1 { margin: 0 0 24px; font-size: 28px; line-height: 1.2; }
h2 { margin: 32px 0 8px; font-size: 16px; }
label { display: block; margin: 16px 0 4px; font-weight: 600; }
input, select, textarea, button { font: inherit; min-height: 44px; border-radius: 8px; }
input:not([type=checkbox], [type=radio]), select, textarea { width: 100%; padding: 8px 12px; background: var(--panel); color: var(--ink); border: 1px solid var(--soft); }
input[type=checkbox], input[type=radio] { width: 24px; height: 24px; min-height: 24px; flex: none; accent-color: var(--accent); }
button { padding: 8px 16px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); cursor: pointer; }
button.main { width: 100%; margin-top: 16px; border-color: transparent; background: var(--accent); color: var(--on-accent); font-weight: 600; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
.big { margin: 0; font-size: 40px; line-height: 1.2; font-weight: 700; font-variant-numeric: tabular-nums; }
.soft { color: var(--soft); } .error { margin: 4px 0 0; color: var(--bad); }
ul { list-style: none; margin: 0; padding: 0; }
li { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-top: 1px solid var(--line); }
li > :first-child { flex: 1; margin: 0; font-weight: 400; overflow-wrap: anywhere; }
li label { display: flex; align-items: center; gap: 12px; min-height: 44px; }
</style>
</head>
```

## 2. The page and its script: take ONE of these and change it

### A. It works something out

For anything that turns what's typed or picked into an answer. Nothing is saved.

```html
<body>
<main>
  <h1>Fuel for a trip</h1>
  <label for="distance">Distance in km</label>
  <input id="distance" inputmode="decimal" autocomplete="off">
  <label for="car">Car</label>
  <select id="car"><option value="5">Small</option><option value="8">Large</option></select>
  <h2>Fuel needed</h2>
  <p class="big" id="answer" aria-live="polite">–</p>
</main>
<script>
const $ = (id) => document.getElementById(id);
const number = (id) => $(id).value.trim() === "" ? NaN : Number($(id).value.replace(",", "."));

function draw() {
  const litres = number("distance") * number("car") / 100;
  $("answer").textContent = Number.isFinite(litres) && litres >= 0 ? litres.toFixed(1) + " litres" : "–";
}
document.addEventListener("input", draw);
draw();
</script>
</body>
</html>
```

Asked for a button? Put `<button class="main" id="go">Work it out</button>` after the fields and
use `$("go").onclick = draw;` in place of the last two lines of the script.

### B. It keeps a list

For anything people add to, tick off or remove, and find again next time.

```html
<body>
<main>
  <h1>Packing</h1>
  <form id="form">
    <label for="name">Thing to pack</label>
    <input id="name" autocomplete="off">
    <button class="main">Add</button>
  </form>
  <h2>To pack</h2>
  <p class="soft" id="empty">Nothing yet. Type the first thing above.</p>
  <ul id="list"></ul>
</main>
<script>
const $ = (id) => document.getElementById(id);
const KEY = "packing";
let items = [];
try { items = JSON.parse(localStorage.getItem(KEY)) || []; } catch {}

// Call this after every change to items. It saves them and shows them.
function update() {
  try { localStorage.setItem(KEY, JSON.stringify(items)); } catch {}
  $("empty").hidden = items.length > 0;
  $("list").replaceChildren(...items.map((item) => {
    const row = document.createElement("li"), label = document.createElement("label");
    const box = document.createElement("input"), remove = document.createElement("button");
    box.type = "checkbox";
    box.checked = item.done;
    box.onchange = () => { item.done = box.checked; update(); };
    label.append(box, " " + item.name);
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", "Remove " + item.name);
    remove.onclick = () => { items = items.filter((other) => other !== item); update(); };
    row.append(label, remove);
    return row;
  }));
}
$("form").onsubmit = (event) => {
  event.preventDefault();
  const name = $("name").value.trim();
  if (name) { items.push({ name, done: false }); $("name").value = ""; update(); }
  $("name").focus();
};
update();
</script>
</body>
</html>
```

## 3. Other things it may need

- **Settings:** a form filled from what was saved. On or off is a checkbox; one of a few, radio
  buttons in a `<fieldset>` with a `<legend>`; one of many, a `<select>`. After saving, say
  "Saved." in a `<p role="status">`.
- **Wrong input:** say what's wrong and how to fix it, in a `<p class="error" role="alert">` under
  the field, and keep what was typed.
- **Something that can't be undone and matters** asks first, in a `<dialog>` opened with
  `showModal()`: name what will be lost, put Cancel first.
- Text a person typed goes in with `textContent` or `append`, never `innerHTML`.
- Every field has a visible `<label>`. A button says what it does: "Add", not "Submit".
- One coloured button. No emoji, gradients, shadows or cards inside cards.

## 4. Before you finish

- [ ] The top is there whole, from `<!doctype html>` to `</head>`
- [ ] Every element the script asks for is on the page, and every function it calls is written
- [ ] Everything asked for is there, and nothing that wasn't

More: [Ten usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/),
[Ten principles of good design](https://www.vitsoe.com/us/about/good-design),
[GOV.UK design principles](https://www.gov.uk/guidance/government-design-principles),
[ARIA patterns](https://www.w3.org/WAI/ARIA/apg/).
