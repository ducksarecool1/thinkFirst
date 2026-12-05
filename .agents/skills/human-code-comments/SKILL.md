---
name: human-code-comments
description: >-
  Write concise, natural, developer-style code comments that explain intent,
  edge cases, and trade-offs without sounding like AI. Use whenever writing,
  editing, or reviewing code comments.
---

# Human Code Comments

When writing or editing code comments:

- Explain *why* something is done or what non-obvious constraint/edge case exists, not what the syntax already shows.
- Keep comments brief (usually 1 short line or a tight fragment).
- Write like a practical engineer: plain words, no fluff, no hype, no robotic transitions, no emojis.
- Do not add comments to self-explanatory lines or boilerplate.
- Match the surrounding style and tone of the file.

The reasoning behind this is simple: code comments are meant to be simple to understand for humans to quickly navigate and understand the codebase. They should not be verbose or overly formal, but rather concise and to the point, providing just enough context to clarify intent or highlight important considerations.

Comments should not have periods. Some example comments:

calculate happiness values

set up main app logic

fix edge case for empty input, in order to [reasoning]