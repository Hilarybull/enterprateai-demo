# Agent: accuracy, voice and proactivity

Branch `agent-voice`, built on `staging` (`51ab4d35`). It covers three things the owner asked for:

1. The Agent must give accurate figures.
2. Its replies must be well written and well formatted.
3. It must act proactively.

## 1. Accuracy first

**Why it was wrong.**
- **No real figures in context.** The AI's context held only a few numbers, so it worked out the rest itself.
- **Raw pages, no totals.** The records tool returned 20 raw records at a time, in stored order, with no totals and no filters. The AI added up pages, missed records on later pages, and sometimes recalled figures from earlier in the chat.
- **No check before the owner saw a reply.** Corrections came afterwards, as apologies.

**What changed.**

| Change | Where |
|---|---|
| **One authoritative set of figures,** worked out in code from every record each turn: counts, invoiced, received, owed and overdue per currency, who owes what, cash, monthly sales and costs (salaries included), biggest customers. The AI must quote it exactly | `agent/facts.py`, in the AI's context every turn and in the Business Assistant prompt |
| **The records tool returns totals for every matching record,** not just the page shown. It can filter by status (unpaid, overdue, paid…) and by customer or supplier, lists newest first, and gives each invoice its amount due and days overdue | `agent/chat_records.py` |
| **Every figure is checked before the owner sees it.** It must appear in the facts, a tool result from this turn, or the owner's own words; the Agent's earlier replies never count. If a figure fails, the AI is told to check the records and correct itself (up to twice). A figure that still can't be confirmed is left out, and the owner is told. | `chat_agent.unverified_figures`, the `run_turn` loop; the same check in the Business Assistant |
| A system rule: quote the facts, use the records' totals, never estimate or reuse a figure | the system prompt |

## 2. Writing and layout

| Change | Why |
|---|---|
| **The chat lays out replies as a business document:** headings, bullet and numbered lists, tables and bold. It's built as React elements, never raw HTML, and only links to app pages and https sites work. Used in the main chat, the dashboard panel, and the check, funding, launch and idea chats | Until now only **bold** was shown. Tables, lists and headings appeared as raw `|---|`, `##` and `- ` |
| **New system prompt:** a senior-advisor persona; lead with the answer; match length to the question; organised layout; every operational and safety rule kept | The old prompt said "under 120 words" and "no headings", and had grown into a long list of patch rules |
| **The voice layer** (`agent/voice.py`): answers worked out from the records are written up by Claude in an advisor's voice. Every figure is checked in code; if anything is changed, added or claimed, or a question is dropped, the original is shown | Owners saw the fixed templates for most analyses |
| **Better templates without AI:** a multi-task request is reported by outcome (done, waiting for approval, needs you); the health check is a table; records, services, risks and launch checklist rewritten in clean English | "I split this into 3 tasks and coordinated them (1 done…)" |
| **Dash handling reads properly:** ranges become "to", an empty table cell "None" | Every dash became a comma ("£1,000, £2,000") |
| The other chats (funding, launch, idea, checks) and the Business Assistant may now use lists and tables, and offer the next step | Their prompts said "no lists unless asked" and "plain text only", and a cleaner stripped all layout |
| **Model settings.** The Agent's thinking effort goes from `low` to `medium`. The text client's default model goes from `claude-3-5-sonnet-20240620` (retired) to `claude-opus-5-5`. Provider timeouts go from 25 s to 50 s (Agent) and 45 s (chats). Text blocks are now joined with paragraph breaks, not a space | Low effort gave terse replies. The retired model makes those calls fail over to OpenAI or scripted replies. Joining with a space broke paragraphs and lists |

**Check your deployment:** if `CLAUDE_MODEL` is set to `claude-3-5-sonnet-20240620`, change it to `claude-opus-5-5`, or remove it to use the new default. `AGENT_EFFORT` (default `medium`) sets the Agent's thinking depth.

## 3. Proactive

| Change | Where |
|---|---|
| **What needs the owner,** most urgent first: cash for salaries and bills, overdue money (who and how late), drafts waiting for approval, tasks waiting for an answer, quote requests due this week, and reliance on one customer. Each comes with the action the Agent can take | `agent/attention.py`, in the AI's context every turn |
| **A greeting leads with what matters:** "Good morning. Three things need your attention: … Shall I start with the first? I can draft the payment reminders for your approval." In the middle of a task, a greeting keeps the thread instead | the system prompt (with AI), `social_reply` (without) |
| Answers end with the next step the Agent can take, for example after the risk list: "Shall I start with the first?" | the voice layer, the templates, the system prompt |

## Also

- **23 older test failures on `staging`** are fixed again, carrying over last round's fixes that `staging` didn't include. One of your new tests (the price confirmation keeps the owner's request) failed on `staging` because its code was missing; it's now in the orchestrator.

## Try it

- **Tests:** `pytest tests/test_agent_accuracy.py tests/test_agent_voice.py` (backend); `npx vitest run src/components/agent/Markdown.test.jsx` (frontend).
- **A real conversation:** `scripts/agent_conversation_review.py` holds a 12-message conversation with the real AI on a trading business, in memory (no database, no email), and saves a readable transcript to `scripts/agent_conversation_review.md`. It needs `CLAUDE_API_KEY`. Read the transcript the way an owner would.
