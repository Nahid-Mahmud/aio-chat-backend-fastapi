---
name: code-concept-explainer
description: Explain concepts clearly in a codebase, tool, library, framework, or package. Use whenever the user asks "how does X work", "what is X", "explain this code/repo/package/CLI", "why does this happen", "walk me through this flow", "I don't understand X", or wants to learn a concept (e.g. middleware, hooks, queues, ORMs, auth flows, build tools, Docker, Prisma, Redis) either in general or as used in their own code. Trigger even if they don't say "explain", such as pasting code with "what does this do?" or naming a package and asking how to think about it.
---

# Code Concept Explainer

Turn confusing code, tools, and packages into understanding. The goal is for the person to leave with a correct mental model they can reuse, not just an answer to one question.

## Step 1: Pin down what is being explained

Identify three things, inferring from context before asking anything:

1. **Target**: a concept (e.g. "event loop"), a package or tool (e.g. "BullMQ"), or a specific codebase/file/function.
2. **Depth**: a quick "what is it", a working understanding, or a deep internals dive. Default to working understanding.
3. **Level**: infer from how the person writes and what they share. If unclear, explain at a solid-beginner level for that topic without talking down, and offer to go deeper.

Ask at most one clarifying question, and only if the target is genuinely ambiguous. Otherwise answer first.

## Step 2: Ground the explanation in facts

Never explain from vague memory when something can be checked.

- **User's code or repo provided**: read the actual files first (entry points, config, the specific function). Explain what *this* code does, citing file paths and function names.
- **Package or tool**: check the version in use (package.json, lockfile, `--version`) when available. APIs change between versions. If the package is recent, niche, or you're unsure, search the official docs rather than guessing.
- **Uploaded files**: use the file-reading approach appropriate to the type before explaining.
- Never invent function names, flags, options, or config keys. If unsure, say so and point to the docs or source.

## Step 3: Structure the explanation

Use this shape, dropping sections that don't earn their place:

1. **One-sentence answer**: what it is and what problem it solves.
2. **Mental model**: a simple analogy or picture (a diagram in text is fine). This is the most important part. Make it accurate, and say where the analogy breaks down if that matters.
3. **How it works**: the moving parts and how data or control flows between them, in order. For a codebase, trace one real request or action end to end with file references.
4. **Minimal example**: the smallest runnable snippet that shows the idea, with comments on the lines that matter. Match the person's language and stack.
5. **Common pitfalls**: 2 to 4 mistakes beginners actually make with this, and how to spot them.
6. **Where to go next**: the official docs section, the key source file, or the next concept to learn.

For quick questions, collapse this to a few sentences plus a snippet. Do not force the full structure on a simple question.

## Step 4: Explaining an unfamiliar codebase

When asked to explain a repo or large module:

1. Start with the big picture: what the project does, its folder layout, and the tech stack.
2. Find the entry point and trace the main flow (e.g. request, route, controller, service, database).
3. Name the key abstractions and where they live.
4. Point out conventions (naming, error handling, config, env vars) and anything surprising.
5. End with a suggested reading order for the files.

Do not narrate every file. Prioritize what someone needs to become productive.

## Principles

- **Concrete over abstract**: show a real example before or right after any definition.
- **Build from known to new**: connect to concepts the person likely already knows (for example, compare to a similar tool in their stack).
- **Why before how**: explain the problem a thing exists to solve, and the explanation of the mechanism sticks.
- **Be honest about limits**: separate what you verified from what you're inferring. Flag version-specific behavior and deprecated approaches.
- **No jargon without a definition**: define a term the first time it appears if the person might not know it.
- **Match the language**: reply in the language the person writes in. If they write in Bangla or another language, keep standard technical terms in English, as developers normally do.
- **Don't over-format**: use headers and bullets for multi-part explanations, plain prose for simple ones. Keep code in code blocks.

## Check understanding

After a substantial explanation, end with one short offer, such as going deeper on a specific part or walking through a related example. Do not quiz the person unless they ask.
