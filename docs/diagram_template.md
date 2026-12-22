# Graphs, figures and diagrams as text

ThinkFirst draws graphs, figures and diagrams from plain text. The study engine writes them
into flashcards and practice questions when a subject needs them, and they work in notes too.
The code that reads them is in `app/graphing.py`; `app/widgets/graph_view.py`
draws them.

Each one is a fenced code block inside ordinary study text. The text around it can use
markdown and keyboard maths (see the last section).

## Graphs

````
```graph
title: Vertex form
y = a(x - h)^2 + k
slider a: -3..3 = 1
slider h: -5..5 = 2
slider k: -5..5 = -3
point (h, k) "vertex"
x = h
x: -8..8
y: -8..8
```
````

| Line | What it does |
|---|---|
| `title: text` | Heading above the graph. |
| `y = expression` | A curve. `f(x) = ...` and a bare expression work too. Up to 6 curves. |
| `x = 3` | A dashed vertical line. A slider name works: `x = h`. |
| `slider a: -3..3 = 1` | A slider for a one-letter variable, from -3 to 3, starting at 1. Add `step 0.5` for set steps. Up to 6. |
| `point (2, -3) "label"` | A dot with its coordinates. The coordinates can use sliders. |
| `x: -6..8`, `y: -4..10` | The window. Without `y:`, the graph fits itself to the curves. |
| `# text` | A comment; ignored. |

Expressions use `x` and the slider names, with `+ - * / ^`, brackets, `|x|` for absolute
value, and `sin cos tan asin acos atan sec csc cot sinh cosh tanh sqrt cbrt abs ln log exp
floor ceil round sign`, plus `pi` and `e`. Multiplication can be left out: `2x`, `3(x + 1)`,
`ax^2`. `log` is base 10, `ln` is natural.

Expressions are read by a small parser, never run as Python, so a graph can only ever do
arithmetic.

In the app: drag to move around, Ctrl+scroll or the + and − buttons to zoom, double-click
or Reset to go back, and hover near a curve to read a point off it.

## Figures

A scale drawing for geometry, word problems and objects.

````
```figure
title: Ladder against a wall
polygon (0,0) (6,0) (0,8)
line (0,0) (6,0) "6 m"
line (6,0) (0,8) "10 m" yellow
angle (0,8) (0,0) (6,0)
```
````

| Line | What it does |
|---|---|
| `line (x,y) (x,y)`, `arrow`, `polygon` | Drawn through the points. |
| `circle (x,y) r`, `ellipse (x,y) rx ry` | Around a centre. |
| `box (x,y) width height` | From its bottom left corner. |
| `arc (x,y) r start end` | Part of a circle, in degrees. |
| `angle (a) (corner) (b)` | An angle mark; a square one at 90 degrees. |
| `point (x,y)`, `label (x,y) "text"` | A dot, or text alone. |

Any line can end with `"text"`, a colour (`accent pink yellow green muted white`), `dashed` or
`filled`. The figure is scaled to fit, so use the problem's own units.

## Diagrams

````
```diagram
title: Picking a method for a quadratic
start "ax² + bx + c = 0" pill
node fac "Factor" green
node sq "Complete the square" yellow
node qf "Quadratic formula" pink
start -> fac "it factors nicely"
start -> sq "a = 1 and b is even"
start -> qf "anything else"
note qf: Always works. Work out b² − 4ac first.
```
````

| Line | What it does |
|---|---|
| `node id "Label"` | A box. The word `node` can be left out when a label follows: `start "Begin" pill`. |
| …`box`, `circle`, `pill`, `diamond` | Its shape (box if none). |
| …`accent`, `pink`, `yellow`, `green`, `muted` | Its colour (accent if none). |
| …`at 30,70` | Where it goes, from 0 to 100 across and down. Leave it out to place it automatically. |
| `a -> b "label"` | An arrow. `a <-> b` points both ways, `a -- b` is a plain line. A node used here without a `node` line is made with its id as the label. |
| `note id: text` | Shown under the diagram when that node is clicked. |
| `direction: down` | Automatic layout flows top to bottom instead of left to right. |
| `title: text` | Heading above the diagram. |

Up to 24 nodes. Automatic layout puts each node one column further than the longest chain
of arrows leading to it, and puts a cycle (`a -> b -> c -> a`) round a ring.

In the app: drag nodes around, hover one to light up its arrows, click one to read its note,
and Reset to put everything back.

## Text around them

Study text is markdown: `**bold**`, `*italic*`, `` `code` ``, `# headings`, `- bullets`,
`1. numbered steps`, `> quotes`, and `---` for a line.

Maths goes in `$...$` (or `$$...$$` on its own line, centred) in keyboard form:

| Type | Shows |
|---|---|
| `x^2`, `x^{n+1}`, `2^10` | x², xⁿ⁺¹, 2¹⁰ |
| `a_1`, `a_{n+1}` | a₁, aₙ₊₁ |
| `sqrt(x)`, `\sqrt{x+1}` | √(x), √(x+1) |
| `\frac{1}{2}`, `\frac{a+b}{2}` | ½, (a+b)/2 |
| `+-`, `<=`, `>=`, `!=`, `->` | ±, ≤, ≥, ≠, → |
| `\pi`, `\theta`, `\alpha`, `\Delta` | π, θ, α, Δ |
| `\times`, `\div`, `\cdot`, `\infty`, `30\degree` | ×, ÷, ·, ∞, 30° |

Outside `$...$` the backslash commands and `x^2`-style powers still work. Inside it, bare
words like `pi` and `theta` also become symbols, and `*` between terms becomes a dot.

A typed answer in Learn matches however the maths was written: `x^2` matches x².
