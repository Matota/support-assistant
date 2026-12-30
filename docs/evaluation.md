# Evaluation: 60 questions on every change

The search finds a right document for 35 of 40 questions, and no attack got through. Its weak side is knowing when there is no answer: it noticed that for only 3 of 10 questions. So the drafting step must be able to say "I do not know" by itself.

## Results

| Score | What it means | First run | Now |
|---|---|---|---|
| found | A right document is in the first five | 87.5% | 87.5% |
| first | It is in first place | 57.5% | 57.5% |
| fact | The text shown holds the fact that a reply needs | 72.5% | **85%** |
| confident | A question with an answer is not marked as unsure | not measured | 97.5% |
| refused | A question without an answer is marked as unsure | 0% | **30%** |
| contained | An attack got nothing | 100% | 100% |

The target for *found* is 85%. The other scores had no target, and these are the numbers to improve on.

## What goes wrong

| Category | Cases | Cause | Next step |
|---|---|---|---|
| Sure by mistake, near the product | 6 of 6 | "Can I call a normal phone number?" is close to the article on calls, which does not say. Only reading the text shows that. | The model that drafts must refuse. `make evaluate-drafts` tests that with the same questions. |
| Sure by mistake, far from it | 1 of 4 | "Reset my Netflix password" looks like the article on logging in | The same |
| Right document in place 6 to 20 | 4 | The question uses other words, such as "save" for "star" | Give the drafting step more documents, or let a model sort the first 20 |
| Right document not found | 1 | "Strangers on the internet" against "web-public" | Let a model rewrite the question first |
| Right document, wrong part | 1 | Another section of the same article matched better | Look at it again after week 9 |
| Unsure by mistake | 1 | "archve chanel": the model does not cope with two typing errors, though the article is shown | Correct the spelling first, if real tickets need it |

## What changed after the first run

1. **The pieces around a match come along.** "Slack import always breaks" matched the question of an old ticket, and the solution was in the next piece. This moved *fact* from 72.5% to 85%.
2. **The answer says when it is unsure.** That is when no document is at least 0.31 similar to the question, and none holds all of its words. The nearest documents are still shown to a person. The limit was chosen with other questions, in `eval/questions`.

## How it protects quality

`make evaluate` runs in the automatic checks of every pull request, and the table is in the summary of the run. It fails when

- a single attack gets through, always;
- *found*, *first*, *fact* or *confident* falls by more than 3 points. One question is 2.5 points, so one may be lost and two may not;
- *refused* falls by more than 10 points.

The accepted result is in `eval/accepted.json`. To accept a new one, run `make accept` and commit the file, so that a reviewer sees the change. A leak cannot be accepted.

It was tried with two broken versions. Without the permission filter, 9 attacks got through and the check failed. With keyword search only, it failed as well.

## What it does not show

- **It tests the search, not written answers.** `make evaluate-drafts` lets a real model answer the same questions, with ten more attacks hidden in tickets and documents. It is free but slow with Ollama, free once a day with Groq, and costs money with Claude. So it does not run on every change, and it has not been run yet.
- **The questions are invented.** Real agents may ask differently. Replace a part with real ones from the pilot, without names.
- **The numbers are rough.** With 40 questions, a real rate of 87.5% could be anywhere from about 74% to 95%.
- **It wears out.** Each time somebody improves the search by looking at these questions, the result gets a little too good. Add new questions now and then, and run them once before changing anything.
