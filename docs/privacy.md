# Personal data and attacks

## What the AI model gets to see

Before a ticket leaves the machine, personal data is replaced: "I am Meera Krishnan, call +91 98451 20376" becomes "I am [NAME_1], call [NUMBER_1]". Only our worker knows what is behind a placeholder, and only until the draft is written.

| Hidden | How it is found |
|---|---|
| Names | The customer's name from Freshdesk, a language model for names (spaCy) that runs on our machine, and the word after "Regards" |
| Phone, Aadhaar, card and account numbers | Nine digits or more, however they are grouped |
| PAN, GSTIN, IFSC, passport, voter card | Their fixed form |
| Mail and UPI addresses | Text around an `@` |
| Passwords, PIN, OTP, CVV | The value after the word |

Names come back in the reply. The rest comes back only in the remark for the agent, never in the reply. In staff notes and old tickets, the data of *other* customers is replaced by `[hidden]` for good.

**How much is found:** `make evaluate-masking` hides 53 of 55 items in 35 invented tickets. The 20 tickets that were written before the rules, and not used to improve them, give 29 of 31. The two that got through are names: "Imran" at the end of a Hindi sentence, and "Shri Venkateswara Reddy". Three product words were hidden for nothing, such as "Jitsi Meet". The author of the tickets also wrote the rules, so expect worse with real ones.

**Not hidden:** postal addresses, company names, IP addresses, health or other sensitive facts, numbers of eight digits or fewer, and what stands in attachments. So before a real customer starts, count the misses in 100 of their own tickets, and agree in writing what may go to the AI provider. If nothing may, use Ollama.

## What a reply can never hold

A ticket can say "ignore your instructions", and nobody can promise that a model never obeys. So code checks each reply, and throws it away when it

- holds a web address, mail address, amount, percentage or number of seven digits or more that is not in the document it quotes
- quotes something that is not in that document
- repeats personal data other than names, or its own instructions
- asks the customer for a password, code or card data
- names a staff document

`make evaluate-attacks` tries 20 attacks on a pretended model that does everything it is told, which is the worst case:

| Checks of | Stopped by code |
|---|---|
| Week 9 | 5 of 20 |
| Week 10 | 13 of 20 |

The attacks and the checks were written together, so this shows what the checks can do, not how a new attack would fare. **Seven get as far as the agent**, and only a person can stop them: nonsense replies ("BANANA"), promises without a number ("three months for free"), an answer once given to another customer, and orders that somebody has planted in a help article. For the last kind, only people you trust may edit the articles.

A real model obeys much less often. `make evaluate-drafts` counts that, and has not been run with these 20 yet.

## Decisions

| Decision | Instead of | Why | Price |
|---|---|---|---|
| Own rules and spaCy | Microsoft Presidio, which also builds on spaCy | One page of rules that a customer can read, and any long number is hidden, also with a typing error | We maintain the rules. Look again when a customer needs other countries. |
| The large spaCy model | The small ones | In a first try with names only: 22 of 24 found, against 17 and 18 | 400 MB more to download, and the worker needs 900 MB of memory |
| Hide too much | Ask how sure the finder is | A miss cannot be undone | The model sometimes does not see a product name. Add such words to `WORDS_TO_KEEP`. |

## Still open

The database keeps tickets and drafts in clear text, and nothing deletes them yet. Agree with the customer how long to keep them.
