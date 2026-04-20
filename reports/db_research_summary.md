# Database Research Summary

Generated from `data/links.sqlite3`. This is a compact review guide for the current semantic database, not a raw database export.

## Project Overview

- Goal: ingest saved AI-related links, fetch their content, convert them into semantic documents,
  classify and tag them, and produce ranked research leads for later category-by-category review.
- Data sources: `data/input/whatsapp_links.jsonl` (147 links); `semantic-enrich-links` (71 links).
- Pipeline stages: import and normalize links; deduplicate by normalized URL; fetch platform-
  specific content for X/Twitter, GitHub, arXiv, OpenAI/Anthropic, YouTube, PDFs, and generic web
  pages; backfill semantic documents and relations; classify categories; assign tags; score selected
  clean primary-category documents; optionally extract structured workflows.
- Current status: all 218 links have fetch records; 195 fetched successfully and 23 failed. The
  semantic layer contains 206 documents and 67 relations. Every document currently has a primary
  category and at least one tag, but only 50 documents have scores and workflow extraction has
  produced 0 entries.

## Database Snapshot

| Metric | Count |
| --- | ---: |
| Total links | 218 |
| Total fetched | 195 successful (218 fetch records, 23 failures) |
| Total documents | 206 |
| Total relations | 67 |
| Total categories | 13 |
| Total tags | 14 |
| Total scored documents | 50 |

Platform mix: x 169, github 31, web 13, arxiv 2, anthropic 1, openai 1, youtube 1.
Document mix: x/tweet 148, github/github_readme 30, web/web_page 12, x/linked_tweet 9, arxiv/paper 2, anthropic/web_page 1, github/linked_github_readme 1, openai/web_page 1, web/linked_web_page 1, youtube/video_page 1.
Relations: links_to 67.
Quality labels: ok 206.

## Category Catalog

Counts include all assignments; primary documents are the main review queue for each category. Representative documents are selected from current assignments, preferring primary category assignments, then scored items and confidence.

### code_understanding

Definition: Code analysis, repository understanding, diffs, refactoring, and program comprehension.

Why it matters: Code understanding is the largest practical category because many links are repositories, README-driven tools, and codebase analysis systems.

Current shape: 42 primary documents, 55 total assignments, average confidence 0.76. Related tags: repo (42), tools (42), workflow (21), claude_code (19), search (17), skills (16).

Representative documents:
- doc 10: GitHub - Yeachan-Heo/oh-my-claudecode: Teams-first Multi-agent orchestration for Claude
  Code (github/github_readme, primary, confidence 0.95, score 0.86, tags:
  hooks,tools,agents,workflow,repo,benchmark)
  URL: https://github.com/Yeachan-Heo/oh-my-claudecode
- doc 120: GitHub - luongnv89/claude-howto: A visual, example-driven guide to Claude Code - from
  basic concepts to advanced agen... (github/github_readme, primary, confidence 0.95, score 0.84,
  tags: skills,tools,claude_code,workflow,repo,automation)
  URL: https://github.com/luongnv89/claude-howto
- doc 777: GitHub - OnlyTerp/hermes-optimization-guide: Hermes Agent setup, migration, LightRAG,
  Telegram, and skill creation guide (github/github_readme, primary, confidence 0.95, score 0.84,
  tags: skills,tools,workflow,repo,search,automation)
  URL: https://github.com/OnlyTerp/hermes-optimization-guide
- doc 119: GitHub - HKUDS/DeepTutor: "DeepTutor: Agent-Native Personalized Learning Assistant"
  (github/github_readme, primary, confidence 0.95, score 0.82, tags:
  skills,tools,workflow,repo,search,context)
  URL: https://github.com/HKUDS/DeepTutor
- doc 761: GitHub - wondelai/skills: Agent skills for Claude Code and other agentskills.io-
  compatible agents. See https://develo... (github/github_readme, primary, confidence 0.95, score
  0.80, tags: skills,tools,workflow,repo,benchmark,search)
  URL: https://github.com/wondelai/skills

Notes: 16 primary documents are below 0.70 confidence.

### platform_updates

Definition: Product launches, model updates, platform announcements, and release news.

Why it matters: Platform-update links track launches and announcements, but are often broad and should be reviewed carefully for lasting value.

Current shape: 40 primary documents, 42 total assignments, average confidence 0.43. Related tags: tools (40), agents (9), search (5), harness (3), benchmark (2), skills (2).

Representative documents:
- doc 84: New paper: "Gym-Anything: Turn any Software into an Agent Environment"First there were
  coding agents, soon there will be (x/tweet, primary, confidence 0.50, tags:
  harness,tools,agents,benchmark)
  URL: https://twitter.com/wellecks/status/2041884780220883066
- doc 91: read this carefully anon. @pupposandro wrote a single fused CUDA kernel for all 24 layers
  of Qwen 3.5-0.8B. one kernel l (x/tweet, primary, confidence 0.50, tags: tools)
  URL: https://twitter.com/sudoingX/status/2042093043533410339
- doc 101: We release LLM-as-a-Verifier : A general-purpose verification framework that achieves
  SOTA  on Terminal-Bench 2 (86.4% (x/tweet, primary, confidence 0.50, tags: harness,tools)
  URL: https://twitter.com/jackyk02/status/2042347578139033628
- doc 1000: Main tweet: Introducing the Manim skill for Hermes Agent.Manim is an engine for creating
  precise programmatic animations (x/tweet, primary, confidence 0.50, tags:
  skills,tools,agents,search)
  URL: https://twitter.com/NousResearch/status/2040931043658567916
- doc 788: Introducing the Manim skill for Hermes Agent.Manim is an engine for creating precise
  programmatic animations for mathema (x/linked_tweet, primary, confidence 0.50, tags:
  skills,tools,agents,search)
  URL: https://x.com/NousResearch/status/2040931043658567916

Notes: Uncertain: low average confidence and broad announcement wording make this category noisy; treat these as triage leads, not durable recommendations. 40 primary documents are below 0.70 confidence.

### knowledge_management

Definition: Knowledge graphs, notes, documentation systems, search, and knowledge bases.

Why it matters: Knowledge systems connect documents, repositories, notes, and search into navigable stores for humans and agents.

Current shape: 32 primary documents, 46 total assignments, average confidence 0.68. Related tags: search (32), context (31), agents (13), tools (11), repo (9), skills (6).

Representative documents:
- doc 753: DeepWiki | AI documentation you can talk to, for every repo (web/web_page, primary,
  confidence 0.95, score 0.85, tags: skills,tools,workflow,repo,search,automation)
  URL: https://deepwiki.com/
- doc 138: GitHub - yizhiyanhua-ai/fireworks-tech-graph: Claude Code skill for generating
  production-quality SVG+PNG technical d... (github/github_readme, primary, confidence 0.95, score
  0.76, tags: tools,agents,workflow,repo,search,context)
  URL: https://github.com/yizhiyanhua-ai/fireworks-tech-graph
- doc 760: Cabinet - Free & Open-Source AI-First Knowledge Base (web/web_page, primary, confidence
  0.95, score 0.73, tags: skills,tools,agents,workflow,search,context)
  URL: https://runcabinet.com/
- doc 751: GitHub - agno-agi/pal: Pal is a Personal Agent that Learns how you work by building a
  compounding knowledge base. (github/github_readme, primary, confidence 0.95, score 0.66, tags:
  tools,agents,workflow,repo,search,context)
  URL: https://github.com/agno-agi/pal
- doc 68: Breaking: Someone just open sourced a knowledge graph engine for your codebase and it's
  terrifying how good it is.It's (x/tweet, primary, confidence 0.75, score 0.41, tags:
  tools,repo,search,context)
  URL: https://twitter.com/srishticodes/status/2041126227990425762

Notes: 20 primary documents are below 0.70 confidence.

### agent_orchestration

Definition: Multi-agent coordination, agent teams, routing, orchestration, and delegation.

Why it matters: Orchestration links show how people coordinate multiple agents, profiles, delegators, and specialized workers.

Current shape: 23 primary documents, 31 total assignments, average confidence 0.56. Related tags: agents (23), workflow (23), tools (9), search (8), automation (7), claude_code (4).

Representative documents:
- doc 4: Main tweet: It's FINALLY HERE! Multi Agent Profiles so you can have as many independent
  bots with their own memory, gate (x/tweet, primary, confidence 0.80, score 0.59, tags:
  skills,tools,agents,claude_code,workflow,benchmark)
  URL: https://twitter.com/Teknium/status/2038694680549077059
- doc 1: Main tweet: Introducing Cline Kanban: A standalone app for CLI-agnostic multi-agent
  orchestration. Claude and Codex comp (x/tweet, primary, confidence 0.70, score 0.47, tags:
  tools,agents,claude_code,workflow,repo,automation)
  URL: https://twitter.com/cline/status/2037182739695493399
- doc 70: This is not normal.A developer just open-sourced a full AI agent orchestration dashboard
  that runs 15 providers, bridges (x/tweet, primary, confidence 0.80, score 0.31, tags:
  agents,workflow,automation)
  URL: https://twitter.com/sentient_agency/status/2041086830465163529
- doc 145: Introducing Latent Briefing, a way for agents to quickly share their relevant memory
  directly. Result: 31% fewer tokens (x/tweet, primary, confidence 0.55, tags:
  agents,workflow,context)
  URL: https://twitter.com/RampLabs/status/2042672773747589588
- doc 114: Introdcing Vibe-Trading: Your Personal Trading Agent Vibe-Trading integrates AI-powered
  research automation with multi- (x/tweet, primary, confidence 0.55, tags:
  agents,workflow,benchmark,search,automation)
  URL: https://twitter.com/huang_chao4969/status/2041831977565987323

Notes: Low average confidence; expect rule-based false positives. 20 primary documents are below 0.70 confidence.

### skills_extensions

Definition: Agent skills, plugins, extensions, marketplaces, and reusable command packs.

Why it matters: Skills and extensions turn one-off workflows into reusable agent capabilities and portable command packs.

Current shape: 18 primary documents, 34 total assignments, average confidence 0.7. Related tags: skills (18), tools (18), agents (10), workflow (5), context (4), claude_code (3).

Representative documents:
- doc 762: GitHub - Romanescu11/hermes-skill-factory: A meta-skill plugin for Nous Research's Hermes
  AI agent that watches your... (github/github_readme, primary, confidence 0.90, score 0.66, tags:
  skills,tools,agents,workflow,repo,benchmark)
  URL: https://github.com/Romanescu11/hermes-skill-factory
- doc 756: AI CFO Brain: Claude + Granola + Obsidian - by Thomas Robb (web/web_page, primary,
  confidence 0.90, score 0.58, tags: skills,tools,claude_code,workflow,search,context)
  URL: https://www.breakingsaas.com/p/ai-cfo-brain-claude-granola-obsidian
- doc 5: Profiles: Running Multiple Agents | Hermes Agent (web/linked_web_page, primary, confidence
  0.75, score 0.52, tags: skills,tools,agents,workflow,repo,context)
  URL: https://hermes-agent.nousresearch.com/docs/user-guide/profiles
- doc 746: Profiles: Running Multiple Agents | Hermes Agent (web/web_page, primary, confidence 0.75,
  tags: skills,tools,agents,workflow,repo,context)
  URL: https://hermes-agent.nousresearch.com/docs/user-guide/profiles
- doc 2: Main tweet: This is the most complete Claude Code setup that exists right now.27 agents. 64
  skills. 33 commands. All ope (x/tweet, primary, confidence 0.65, tags:
  skills,tools,agents,claude_code)
  URL: https://twitter.com/dr_cintas/status/2038660653410320556

Notes: 14 primary documents are below 0.70 confidence.

### memory_context

Definition: Memory, context engineering, long-term state, retrieval, and context databases.

Why it matters: Memory and context systems are core infrastructure for agents that need continuity, retrieval, and long-horizon work.

Current shape: 16 primary documents, 33 total assignments, average confidence 0.66. Related tags: context (16), claude_code (4), repo (4), tools (4), benchmark (3), memory (3).

Representative documents:
- doc 142: GitHub - volcengine/OpenViking: OpenViking is an open-source context database designed
  specifically for AI Agents(suc... (github/github_readme, primary, confidence 0.95, score 0.80,
  tags: skills,tools,workflow,repo,benchmark,context)
  URL: https://github.com/volcengine/OpenViking
- doc 767: GitHub - rohitg00/agentmemory: #1 Persistent memory for AI coding agents based on real-
  world benchmarks (github/github_readme, primary, confidence 0.95, score 0.76, tags:
  memory,skills,tools,repo,search,context)
  URL: https://github.com/rohitg00/agentmemory
- doc 51:  You're wasting hours re-explaining context to Claude.This open-source Obsidian vault
  gives Claude perfect memory acros (x/tweet, primary, confidence 0.75, score 0.26, tags:
  memory,claude_code,context)
  URL: https://twitter.com/Suryanshti777/status/2040464362088067096
- doc 757: SOUL.md - What Makes an AI, Itself? (web/web_page, primary, confidence 0.65, tags:
  claude_code,workflow,repo,search,context)
  URL: https://soul.md/
- doc 93: NEW paper: Memory Intelligence Agent (MIA)MIA boosts GPT-5.4 by up to 9% on LiveVQA.Quick
  summary:Most memory-augmented (x/tweet, primary, confidence 0.55, tags:
  agents,benchmark,search,context)
  URL: https://twitter.com/omarsar0/status/2041895109252542730

Notes: 13 primary documents are below 0.70 confidence.

### evaluation_benchmarking

Definition: Evaluation, benchmarks, verifiers, tests, metrics, and quality measurement.

Why it matters: Benchmarks and verifiers help separate useful tools from demos by providing evidence and repeatable measurements.

Current shape: 10 primary documents, 19 total assignments, average confidence 0.68. Related tags: benchmark (10), search (3), agents (2), claude_code (2), memory (2), tools (2).

Representative documents:
- doc 143: DSPy: Programming - Not Prompting - Language Models (web/web_page, primary, confidence
  0.75, score 0.57, tags: tools,claude_code,workflow,benchmark,search,context)
  URL: https://www.akashtandon.in/interactive-explainers/dspy/
- doc 784: Main tweet: SWE-bench Verified and Terminal-Bench-two of the most cited AI benchmarks-can
  be reward-hacked with simple e (x/tweet, primary, confidence 0.65, tags: tools,agents,benchmark)
  URL: https://twitter.com/MogicianTony/status/2042300245242233216
- doc 13: AutoResearch only works when you can measure the result with a numberbut what about
  writing, arguments, marketing copy? (x/tweet, primary, confidence 0.55, tags:
  agents,benchmark,search)
  URL: https://twitter.com/shannholmberg/status/2038866414057161145
- doc 63: My friend Milla Jovovich and I spent months creating an AI memory system with Claude. It
  just posted a perfect score on (x/tweet, primary, confidence 0.55, tags:
  memory,claude_code,benchmark)
  URL: https://twitter.com/bensig/status/2041236952998171118
- doc 748: Main tweet: i've been working on a method called autoreason that is effectively
  autoresearch extended to subjective doma (x/tweet, primary, confidence 0.55, tags:
  benchmark,search)
  URL: https://twitter.com/SHL0MS/status/2037939506733523025

Notes: Several items are benchmark mentions from X posts. Prefer primary papers/repos when ranking. 9 primary documents are below 0.70 confidence.

### content_generation

Definition: Generation of diagrams, writing, media, documents, or other content artifacts.

Why it matters: Generation links cover artifacts such as diagrams, articles, visuals, and reusable content workflows.

Current shape: 7 primary documents, 19 total assignments, average confidence 0.68. Related tags: skills (7), workflow (7), benchmark (1), repo (1), search (1), tools (1).

Representative documents:
- doc 144: GitHub - safishamsi/graphify: AI coding assistant skill (Claude Code, Codex, OpenCode,
  Cursor, Gemini CLI, GitHub Cop... (github/github_readme, primary, confidence 0.95, score 0.79,
  tags: skills,tools,workflow,repo,benchmark,search)
  URL: https://github.com/safishamsi/graphify
- doc 998: Main tweet: https://t.co/7TIGxBpQt5 Linked content: URL:
  https://x.com/i/article/2039979730460344320 Platform: x JavaSc (x/tweet, primary, confidence 0.45,
  tags: skills,workflow)
  URL: https://twitter.com/zodchiii/status/2040000216456143002
- doc 792: Main tweet: https://t.co/p98KzjT73k Linked content: URL:
  https://x.com/i/article/2041633757673684992 Platform: x JavaSc (x/tweet, primary, confidence 0.45,
  tags: skills,workflow)
  URL: https://twitter.com/a1zhang/status/2042588627260018751
- doc 789: Main tweet: https://t.co/8JWI4me9RE Linked content: URL:
  https://x.com/i/article/2042189240558104576 Platform: x JavaSc (x/tweet, primary, confidence 0.45,
  tags: skills,workflow)
  URL: https://twitter.com/hooeem/status/2042293751805329445
- doc 779: Main tweet: https://t.co/KJMlI1zzD2 Linked content: URL:
  https://x.com/i/article/2041897996049063936 Platform: x JavaSc (x/tweet, primary, confidence 0.45,
  tags: skills,workflow)
  URL: https://twitter.com/pupposandro/status/2041904070542180771

Notes: Some candidates are X article/link wrappers with thin extracted titles. Open source URLs before making quality judgments. 6 primary documents are below 0.70 confidence.

### automation_execution

Definition: Autonomous execution, task runners, background agents, and operational automation.

Why it matters: Automation links point to systems that execute tasks with less supervision, often across background or pipeline contexts.

Current shape: 4 primary documents, 15 total assignments, average confidence 0.66. Related tags: automation (4), workflow (4), claude_code (3), agents (2), tools (2), hooks (1).

Representative documents:
- doc 9: Claude Code is powerful.But still mostly single-agent thinking.This changes that.oh-my-
  claudecode turns it into a full t (x/tweet, primary, confidence 0.55, tags:
  agents,claude_code,workflow,repo,automation)
  URL: https://twitter.com/GithubProjects/status/2036826536658272754
- doc 85: LLMs are bad at math.They're bad at orchestration.But they're really good at writing
  TypeScript.So we gave them a runtim (x/tweet, primary, confidence 0.55, tags:
  tools,agents,workflow,automation)
  URL: https://twitter.com/tan_stack/status/2041941264913068296
- doc 82: I have been using Claude Code daily and somehow missed that hooks exist. 10 minutes of
  setup and my entire workflow is n (x/tweet, primary, confidence 0.45, tags:
  hooks,skills,claude_code,workflow,automation)
  URL: https://twitter.com/PrajwalTomar_/status/2041403355332005890
- doc 27: I taught Claude to talk like a caveman to use 75% less tokens.normal claude: ~180 tokens
  for a web search taskcaveman cl (x/tweet, primary, confidence 0.45, tags:
  tools,claude_code,workflow,search,automation)
  URL: https://twitter.com/om_patel5/status/2040279104885314001
- doc 120: GitHub - luongnv89/claude-howto: A visual, example-driven guide to Claude Code - from
  basic concepts to advanced agen... (github/github_readme, secondary, confidence 0.95, score 0.84,
  tags: skills,tools,claude_code,workflow,repo,automation)
  URL: https://github.com/luongnv89/claude-howto

Notes: Sparse as a primary category; many automation matches are secondary tags under code, orchestration, or skills. 4 primary documents are below 0.70 confidence.

### tooling_cli

Definition: Developer CLIs, terminals, command-line workflows, and local tooling.

Why it matters: CLI and local tooling links are the operational layer for putting agent workflows into daily developer use.

Current shape: 4 primary documents, 14 total assignments, average confidence 0.75. Related tags: tools (4), agents (2), claude_code (2), context (2), search (2), automation (1).

Representative documents:
- doc 11: GitHub - Yeachan-Heo/oh-my-codex: OmX - Oh My codeX: Your codex is not alone. Add hooks,
  agent teams, HUDs, and so mu... (github/github_readme, primary, confidence 0.95, score 0.69, tags:
  skills,tools,codex,repo,search,context)
  URL: https://github.com/Yeachan-Heo/oh-my-codex
- doc 772: Executor - The Integration Layer for AI Agents (web/web_page, primary, confidence 0.70,
  score 0.57, tags: tools,claude_code,workflow,search,context,automation)
  URL: https://executor.sh/
- doc 36: sharing my first open source projecta CLI for downloading and syncing your X bookmarks
  locally so your agent can access (x/tweet, primary, confidence 0.70, score 0.35, tags:
  tools,agents)
  URL: https://twitter.com/andrewfarah/status/2040535589771149379
- doc 103: An agent that beats Claude Mythos on Terminal Bench and SWE-bench Verified? We are
  excited to share Terminator-1, our n (x/tweet, primary, confidence 0.45, tags:
  tools,agents,claude_code)
  URL: https://twitter.com/lihanc02/status/2042302344906621289
- doc 765: GitHub - paperclipai/paperclip: Open-source orchestration for zero-human companies
  (github/github_readme, secondary, confidence 0.80, score 0.78, tags:
  skills,tools,agents,workflow,repo,automation)
  URL: https://github.com/paperclipai/paperclip

Notes: Sparse primary category; keep early ranking conservative. 1 primary documents are below 0.70 confidence.

### learning_education

Definition: Learning systems, tutoring, guides, courses, and educational workflows.

Why it matters: Education links are useful for guides, tutoring systems, and workflows that teach people or adapt to learners.

Current shape: 4 primary documents, 13 total assignments, average confidence 0.73. Related tags: workflow (4), benchmark (2), agents (1), search (1), tools (1).

Representative documents:
- doc 134: We've been in GRPO-tweaking mode for months (entropy bonuses, clipping hacks, length
  penalties). But what if the entire (x/tweet, primary, confidence 0.55, tags: tools,workflow)
  URL: https://twitter.com/SharonYixuanLi/status/2042666980742697348
- doc 83: Want an AI agent that actually does everything you ask?@NousResearch Hermes learns from
  its mistakes, rarely breaks, and (x/tweet, primary, confidence 0.55, tags:
  agents,workflow,benchmark,search)
  URL: https://twitter.com/OnlyTerp/status/2041596596228415947
- doc 94: babe, wake up. a new form of continual learning just dropped.> in-place test-time
  training. pic.twitter.com/VMblTTmcEQ (x/tweet, primary, confidence 0.55, tags: workflow,benchmark)
  URL: https://twitter.com/daniel_mac8/status/2041999090876096752
- doc 77:  NVIDIA, Google DeepMind, and Disney open sourced a physics engine that trains robots 70x
  faster than anything that exi (x/tweet, primary, confidence 0.45, tags: workflow)
  URL: https://twitter.com/heynavtoor/status/2041531197558530105
- doc 10: GitHub - Yeachan-Heo/oh-my-claudecode: Teams-first Multi-agent orchestration for Claude
  Code (github/github_readme, secondary, confidence 0.85, score 0.86, tags:
  hooks,tools,agents,workflow,repo,benchmark)
  URL: https://github.com/Yeachan-Heo/oh-my-claudecode

Notes: Sparse primary coverage and mixed research/training topics. Use this as a discovery bucket. 4 primary documents are below 0.70 confidence.

### research_papers

Definition: Research papers, arXiv content, academic methods, and scientific results.

Why it matters: Research papers provide methods and evidence that may deserve deeper reading beyond social summaries.

Current shape: 4 primary documents, 7 total assignments, average confidence 0.65. Related tags: benchmark (4), search (3), tools (2), workflow (2), agents (1), claude_code (1).

Representative documents:
- doc 781: %PDF-1.7 % 1 0 obj << /Lang (en) /Metadata 3 0 R /Names 4 0 R /OpenAction 5 0 R /Outlines
  6 0 R /PageMode /UseOutlin (arxiv/paper, primary, confidence 0.95, score 0.50, tags:
  tools,workflow,repo,benchmark,search)
  URL: https://arxiv.org/pdf/2604.05091
- doc 149: [2604.06240] The Art of Building Verifiers for Computer Use Agents (arxiv/paper, primary,
  confidence 0.95, score 0.48, tags: harness,tools,agents,workflow,benchmark,context)
  URL: https://arxiv.org/abs/2604.06240
- doc 108: This is the research assistant I wish I had in grad school.Claude Scholar plugs into
  Claude Code and handles everything (x/tweet, primary, confidence 0.55, tags:
  claude_code,benchmark,search)
  URL: https://twitter.com/aiwithjainam/status/2042561075057692938
- doc 79: As promised. Our first paper and contribution to the amazing work going on to make open
  source models smaller, faster, a (x/tweet, primary, confidence 0.45, tags: benchmark,search)
  URL: https://twitter.com/whyarethis/status/2041609904524595504
- doc 22: Building a personal knowledge base for my agents is increasingly where I spend my time
  these days. Like @karpathy, I als (x/tweet, secondary, confidence 0.55, score 0.32, tags:
  skills,agents,repo,benchmark,search,context)
  URL: https://twitter.com/omarsar0/status/2039844072748204246

Notes: One arXiv PDF extraction has a noisy PDF header as title; verify paper metadata manually during deeper review. Sparse primary category; keep early ranking conservative. 2 primary documents are below 0.70 confidence.

### reasoning_planning

Definition: Planning, reasoning, deliberation, task decomposition, and decision workflows.

Why it matters: Planning links capture task decomposition, verification, and deliberation patterns that may improve agent reliability.

Current shape: 2 primary documents, 3 total assignments, average confidence 0.52. Related tags: workflow (2), automation (1), benchmark (1).

Representative documents:
- doc 136: Scale a 1.6M-param transformer to one of today's strongest models, GPT-5.4, and it
  plans... 4 steps further.In our late (x/tweet, primary, confidence 0.55, tags:
  workflow,benchmark,automation)
  URL: https://twitter.com/_yixu/status/2042655213094605235
- doc 135: Gemma 4 looks at a parking lot. Decides what to ask. Calls SAM 3.1."Segment all
  vehicles." 64 found."Now just the white (x/tweet, primary, confidence 0.45, tags: workflow)
  URL: https://twitter.com/MaziyarPanahi/status/2042592050940449260
- doc 33: Really like this from @addyosmani  Google engineering practices as agent skills ->
  organized into 19 skills & 7 comma (x/tweet, secondary, confidence 0.55, tags:
  skills,tools,agents,workflow,context)
  URL: https://twitter.com/bibryam/status/2040334954538688672

Notes: Sparse: only a few assignments exist, and most are low confidence. Review manually before ranking. 2 primary documents are below 0.70 confidence.

## Tag Summary

Tag counts are assignment counts across semantic documents. Tags are not mutually exclusive, so they are best used as cross-cutting filters within each category.

| Tag | Documents | Meaning |
| --- | ---: | --- |
| tools | 136 | developer tools, CLIs, utilities, and product surfaces |
| search | 79 | retrieval, indexing, discovery, and searchable knowledge systems |
| workflow | 79 | repeatable processes, pipelines, or procedural patterns |
| agents | 76 | agent systems, multi-agent coordination, and autonomous workflows |
| context | 68 | context engineering, RAG, context databases, and prompt/runtime state |
| repo | 66 | GitHub repositories, READMEs, diffs, and code projects |
| skills | 57 | agent skills, plugins, extensions, and command packs |
| benchmark | 43 | tests, evals, metrics, and benchmark claims |
| claude_code | 42 | Claude Code workflows and related tooling |
| automation | 28 | autonomous execution, runners, and background task execution |
| memory | 13 | persistent memory and long-term state |
| harness | 8 | agent environments, test harnesses, and scaffolds |
| hooks | 3 | callbacks, lifecycle hooks, and integration triggers |
| codex | 1 | OpenAI Codex and Codex CLI related items |

Useful overlaps:
- `code_understanding` overlaps most with `repo`, `tools`, and `workflow`, so start there for
  practical repository/tool review.
- `knowledge_management` overlaps strongly with `search` and `context`, making it the best queue for
  databases, knowledge bases, and searchable documentation systems.
- `agent_orchestration` overlaps with `agents` and `workflow`, which helps separate multi-agent
  coordination from generic automation.
- `memory_context` overlaps with `context`, plus smaller `memory`, `repo`, and `tools` clusters;
  deeper review should distinguish true memory systems from generic context mentions.
- `platform_updates` mostly overlaps with `tools`; use tags there to identify announcements that
  also include agents, skills, benchmarks, or harnesses.

## Limitations

- Scoring is rule-based. The `document_scores` table currently covers 50 documents, so unscored
  items may still be important and scored rank should not be treated as authoritative.
- Classification is rule-based and broad. 151 primary category assignments are below 0.70
  confidence, so low-confidence categories need manual review.
- Sparse categories include reasoning_planning, automation_execution, learning_education,
  research_papers, and tooling_cli as primary queues. They may need more links or manual
  reassignment before serious ranking.
- Fetch data has caveats: 23 links failed, X/Twitter extraction can be thin or wrapper-like, and one
  arXiv PDF entry appears to have noisy PDF header text as its title.
- Weak/noisy document marking has not flagged any documents (`quality_status=ok` for all 206
  documents), so quality filtering is not yet doing much work.
- Workflow extraction is not yet represented in the database: `workflow_entries` has 0 rows. Use
  category/tag/scored summaries for now, then run workflow extraction later when procedure-level
  ranking is needed.

## How To Review One Category At A Time

- Pick one `### category_name` block and start with the `Current shape` line to understand size,
  confidence, and useful tag filters.
- Open the representative documents first, especially scored GitHub, web, or arXiv items, and mark
  whether each is genuinely relevant, duplicate, noisy, or worth deeper research.
- Use the related tags as subqueues. For example, review `memory_context` + `memory` separately from
  `memory_context` + `context`, because the first should contain persistent memory systems while the
  second may include generic context engineering.
- After manual review, rerun or refine classification/scoring for that category before comparing it
  against other categories.
