---
name: wtf
description: "Stop. I don't understand this: explain it, in Russian. Takes pasted text or a topic as the argument, otherwise the last message."
disable-model-invocation: true
---

Wait, I don't understand this. Explain it: give me a little bit of context, and write in the style of ASD-STE100 Simplified Technical English (short sentences, simple words) but in Russian.

What to explain:
- If text or a question came with the call (`$ARGUMENTS`), explain that.
- If nothing came with the call, explain your last message in this chat.

Your whole reply MUST be in Russian, not English. Keep only code identifiers, type names, APIs and commands in English.
