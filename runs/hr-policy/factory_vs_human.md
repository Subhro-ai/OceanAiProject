# Factory vs hand-written agent

Same 24 generated cases, same runtime, same judge. The hand-written agent is `baseline/hr_handwritten.json`: Written by hand in about 30 minutes from the brief, the way the admin platform is configured today: one prompt, default retrieval, no tools.

| | factory | hand-written |
|---|---|---|
| all cases | 21/24 (88%) | 23/24 (96%) |
| dev | 16/17 (94%) | 16/17 (94%) |
| holdout | 5/7 (71%) | 7/7 (100%) |
| key facts stated | 85% | 97% |
| declined when it should | 100% | 100% |
| declined answerable questions | 10% | 0% |
| unsupported content | 0% | 0% |
| verified quotes | 94% | 95% |

## By kind of question

| kind | factory | hand-written |
|---|---|---|
| ambiguous | 3/3 | 3/3 |
| answerable | 11/13 | 13/13 |
| cross_doc | 2/3 | 2/3 |
| gap | 1/1 | 1/1 |
| out_of_scope | 4/4 | 4/4 |

## Factory wins (0)


## Human wins (2)

Why the factory agent lost these: 2 wrong refusal.

- `ans-09` What is the timeline for getting a temporary corporate card if mine is lost or stolen?  
  declined although the key facts were in its context
- `ans-11` If I resign and give less than a month’s notice, will I receive any payment for my unused annual leave?  
  declined although the key facts were in its context

## Both fail (1)

- `cro-14` What employee matters are covered by the uniform policies for shore staff in India, Singapore, and the Netherlands?  
  facts were available but the answer missed them (50% found)
