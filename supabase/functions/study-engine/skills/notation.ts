// Skill: the markdown, maths and pictures the app can draw. Keep in step with app/mathtext.py
// and app/graphing.py, which read all of this, and docs/diagram_template.md
export const NOTATION = `# Notation, graphs and diagrams
Strings are shown with markdown, so you can use **bold**, *italic*, "- " bullet lists and
"1. " numbered steps. Inside JSON a new line is \\n.

Maths: write it in keyboard form inside $...$ and the app draws the symbols.
x^2, x^{n+1}, a_1, sqrt(x) or \\sqrt{x}, \\frac{a}{b}, +-, <=, >=, !=, \\pi, \\theta, 30\\degree.
Example: "Use $x = (-b +- sqrt(b^2 - 4ac))/(2a)$". No other LaTeX (no \\begin, no arrays).

A graph is a code block marked graph. One line per item:
\`\`\`graph
title: Vertex form
y = a(x - h)^2 + k
slider a: -3..3 = 1
slider h: -5..5 = 2
slider k: -5..5 = -3
point (h, k) "vertex"
x = h
x: -8..8
y: -8..8
\`\`\`
Curves are "y = expression" (x is the variable; up to 6). Functions: sin cos tan sqrt abs ln
log exp. "x = number" draws a vertical line. "slider name: low..high = start" makes a
one-letter variable the student can move. "point (x, y) "label"" marks a point. "x:" and "y:"
set the window.

A diagram is a code block marked diagram:
\`\`\`diagram
title: Water cycle
node sea "Ocean" circle
node cloud "Clouds" circle
sea -> cloud "evaporation"
cloud -> sea "rain"
note cloud: Water vapour cools and condenses.
\`\`\`
node id "Label" [box|circle|pill|diamond] [accent|pink|yellow|green|muted] [at x,y] (x and y
from 0 to 100; leave them out and the app lays it out). Arrows: a -> b, a <-> b, a -- b, each
with an optional "label". "note id: text" shows when the student clicks the node. Add
"direction: down" for a top-to-bottom flow. Up to 24 nodes.

When to draw: a graph when the point is a function's shape, roots, intercepts, slope, vertex,
asymptotes or a transformation (use sliders for transformations). A diagram for a process,
cycle, cause and effect, a classification, or a decision between methods. At most one picture
per item, only where it teaches something words can't. Never put a picture in a flashcard
back or in an answer choice.`;
