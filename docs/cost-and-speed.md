# Cost and speed

**The AI model takes nearly all of the time and all of the money that depends on tickets.** Our own steps take about 0.03 s. By estimate, a draft costs about 2 cents with Claude Opus 5.6 and a tenth of a cent with gpt-oss-120b on Groq's paid plan. The estimate is replaced by real numbers once `make evaluate-drafts` and `make report` have run with each model.

## Where the time goes

Measured with the 40 test questions on a machine with 4 cores, without the AI model:

| Step | Half take up to | Slowest |
|---|---|---|
| Search: one embedding and one database query | 27 ms | 33 ms |
| Hide personal data, and check the reply | 4 ms | 38 ms |

So a faster database or a second index would change nothing that an agent notices. The target is 95% of the drafts within 8 s, and only the choice of the model, its effort and the length of the reply matter for it. The time of the model alone is in the log as `model_ms`.

## What a draft costs

| | Tokens (estimated from about 4 characters each) |
|---|---|
| Instructions | 450 |
| Ticket and five documents | 1,300, at most 1,700 |
| Reply, with the model's thinking | 300 to 800 |

| Model | Dollars for a million tokens, in and out | 1,000 drafts, estimated |
|---|---|---|
| Claude Opus 5.6 | 4.00 and 20.00 | $13 to $23 |
| Claude Sonnet 5.6 | 2.00 and 10.00 | $7 to $12 |
| Claude Haiku 5.5 | 0.10 and 0.50 | $0.30 to $0.60 |
| gpt-oss-120b on Groq | 0.33 and 0.71 | $0.80 to $1.20 |
| A model on your own machine | none | the machine |

Prices of 2 January 2027. Groq's were [raised in December 2026](https://pricingsaas.com/news/article/groq-raised-gpt-oss-120b-and-20b-token-prices). Look them up again before you name a price to a customer.

**How to explain it to a customer:** a team with 200 tickets a day pays about $3 to $5 a day for the best of these models. A draft that saves an agent one minute is worth far more than 2 cents. So start with the best model, and change to a cheaper one only when the report shows the same quality.

## What was tried

| Idea | Result | Decision |
|---|---|---|
| Fewer documents for the model | With three, the right one is missing much more often: see below. It would save less than a fifth of a cent a draft with Opus. | No |
| More documents | Eight find 1 more of 70 tuning questions and 2 more of 40 test questions, for two thirds more text | No |
| Prompt caching with Claude | Only the instructions repeat. At about 450 tokens they are around the [minimum of 512](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), and the most that it could save is a tenth of the price. | No. Look again when the instructions grow. Groq does it by itself. |
| A lower effort | `AI_EFFORT=low` is ready. With Claude it should cost less and answer sooner. | Not measured with a real model |
| Batches at a lower price | An answer can take hours | No, an agent is waiting |

| Documents | Right one is there, 70 tuning questions | Right one is there, 40 test questions | Characters |
|---|---|---|---|
| 1 | 71% | 58% | 708 |
| 3 | 83% | 78% | 2,256 |
| **5** | **90%** | **88%** | **3,857** |
| 6 | 91% | 90% | 4,662 |
| 8 | 91% | 92% | 6,334 |
| 10 | 91% | 95% | 8,063 |

`make search-limits` repeats this table.

## When the first model fails

With `AI_BACKUP_PROVIDER`, a second model writes the draft. Without it, tickets wait until the provider is back.

| What fails | How long until the backup is asked |
|---|---|
| Wrong key, or a limit (Groq) | at once |
| Errors of Claude | after one more try |
| No answer at all | 90 s with Claude, 45 s with Groq, 100 s with Ollama |
| Three failures in a row | at once, for five minutes |

Choose the backup by the report too: it must stop the attacks as well as the first one. An alarm tells you when it has been in use three times within half an hour.
