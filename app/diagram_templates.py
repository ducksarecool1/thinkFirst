"""Starting points for the Diagrams tab, and the examples the study engine is shown

Each one is ordinary study text: markdown with maths in it and a ```graph or ```diagram block.
docs/diagram_template.md explains every line these use
"""

TEMPLATES: dict[str, str] = {
    "Function graph": """\
## Graphing a parabola
The graph of $y = x^2 - 4x + 1$ turns at the **vertex**, where $x = -b/(2a) = 2$.

```graph
title: y = x^2 - 4x + 1
y = x^2 - 4x + 1
point (2, -3) "vertex"
x: -2..6
y: -4..8
```
""",
    "Graph with sliders": """\
## Vertex form
Move the sliders to see what each letter in $y = a(x - h)^2 + k$ does.

- $a$ stretches it and flips it when negative
- $h$ moves it left and right
- $k$ moves it up and down

```graph
title: y = a(x - h)^2 + k
y = a(x - h)^2 + k
slider a: -3..3 = 1
slider h: -5..5 = 2
slider k: -5..5 = -3
point (h, k) "vertex"
x = h
x: -8..8
y: -8..8
```
""",
    "Compare functions": """\
## Which grows fastest?
Linear, quadratic and exponential growth from the same start.

```graph
title: Growth compared
y = 2x
y = x^2
y = 2^x
x: 0..6
y: 0..40
```
""",
    "Trig functions": """\
## Sine and cosine
Both repeat every $2\\pi$. Cosine is sine shifted left by $\\pi/2$.

```graph
title: sin x and cos x
y = sin(x)
y = cos(x)
x: -2pi..2pi
y: -1.5..1.5
```
""",
    "Flowchart": """\
## Picking a method for a quadratic

```diagram
title: Solving ax^2 + bx + c = 0
start "ax² + bx + c = 0" pill
node fac "Factor" green
node sq "Complete the square" yellow
node qf "Quadratic formula" pink
start -> fac "it factors nicely"
start -> sq "a = 1 and b is even"
start -> qf "anything else"
note fac: Find two numbers that multiply to ac and add to b.
note qf: Always works. Work out b² − 4ac first.
```
""",
    "Cycle": """\
## The water cycle

```diagram
title: Water cycle
node sea "Ocean" circle
node vapour "Water vapour" circle
node cloud "Clouds" circle
node rain "Rain" circle
sea -> vapour "evaporation"
vapour -> cloud "condensation"
cloud -> rain "precipitation"
rain -> sea "collection"
note vapour: Heat from the sun turns liquid water into gas.
```
""",
    "Concept map": """\
## Photosynthesis

```diagram
title: Photosynthesis
direction: down
node light "Sunlight" yellow
node water "Water" pill
node co2 "Carbon dioxide" pill
node leaf "Chloroplast" diamond green
node sugar "Glucose" green
node oxygen "Oxygen"
light -> leaf
water -> leaf
co2 -> leaf
leaf -> sugar "stored as energy"
leaf -> oxygen "released"
note leaf: 6CO₂ + 6H₂O → C₆H₁₂O₆ + 6O₂
```
""",
    "Blank": "",
}
