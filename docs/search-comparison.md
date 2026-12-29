# Which search finds the right document?

**Use the combined search.** It put a right document in the first five for 63 of 70 questions (90%). Vector search alone got 61, keyword search alone 24.

On the 20 questions written before anything was tuned it reached 85%, which is exactly the target. On 20 questions written after the last change, and run once, it reached 90%.

## Results

A right document in the first five, and in first place:

| Questions | Keyword | Vector | Combined |
|---|---|---|---|
| 1. First 20, written before the first run | 25%, first 20% | 80%, first 70% | **85%, first 80%** |
| 2. 20 more, used while improving | 10%, first 10% | **90%, first 75%** | 90%, first 65% |
| 3. 10 with an exact setting or command | 90%, first 70% | 90%, first 70% | **100%, first 90%** |
| 4. 20 more, written after the last change | 40%, first 35% | **90%, first 65%** | 90%, first 60% |

Combined and vector search are close. On ordinary sentences vector search puts the right document first a little more often. Combined search wins when somebody pastes an exact word, such as `?aadOptscim062020`, which vector search did not find at all. Support tickets are full of such words, so it is worth the small loss.

With 70 questions, one question more or less moves a line by 5 points. Differences of that size mean nothing.

## What changed on the way

The first version was worse than vector search alone:

| First 20 questions, in the first five | Keyword | Vector | Combined |
|---|---|---|---|
| First version | 45% | 80% | 75% |
| Final version | 25% | 80% | 85% |

1. **Missing text.** Some articles import shared parts without a semicolon, and the loader skipped those parts. It now has a test.
2. **Common words.** Words such as "see" and "can" brought in documents about something else. Now only words found in at most 1% of the documents count. This makes keyword search alone worse, because many questions have no such word, but it makes the combination better.
3. **Smaller pieces.** 128 tokens instead of 256. The model was trained on that length.

The changes were chosen by looking at sets 1, 2 and 3. So only set 4 is a fair check.

## What it still gets wrong

| Question | Right document | Why |
|---|---|---|
| how can I stop getting pinged by one busy conversation without leaving the whole channel? | Mute a topic | Neither word of the title is in the question |
| I wrote something wrong, can I fix it after sending? | Edit a message | It finds previews and drafts, which are about the time before sending |
| researcher emailed us about a hole in the product, what do I reply | Note on vulnerability reports | "Hole" is not understood as a security problem |
| how do I make a bot that posts our build results | Add a bot or integration | It finds articles on programming bots |
| create accounts automatically from our company directory | SCIM | The article assumes that people know the name |
| the messages with hidden text that you click to open | Spoilers | The same: only somebody who knows the name finds it |
| outlook inbox full of summaries I never read | Digest emails | The product has an "inbox" of its own |

All seven say the right thing in other words. A larger model, or a language model that rewrites the question first, should help. Week 8 builds a fixed set of 60 questions, and then either idea can be tried and measured.

## How it was measured

286 documents, of which 260 are real help articles. The questions are in [eval/questions](../eval/questions), with the documents that count as right, and the group of the person who asks. The same author wrote the questions and the made-up tickets, so real agents may ask differently. A pilot should start with 20 real tickets.

`make compare` prints all results, question by question.
