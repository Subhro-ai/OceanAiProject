# Regression report

Old run: `runs/hr-policy`  
New documents: `demos/hr-policy-v2/docs`

## Documents

| document | change | similarity |
|---|---|---|
| code_of_conduct.pdf | unchanged | 100% |
| leave_policy.pdf | changed | 96% |
| travel_expense_policy.pdf | unchanged | 100% |

## Old eval set against the regenerated agent

1 broke, 1 fixed, 3 stale, 2 still fails, 17 still passes

| case | before | after | status | why |
|---|---|---|---|---|
| ans-24 | pass | fail | **broke** | declined an answerable question |
| ans-02 | pass | fail | **stale** | missing key facts (0% found) |
| ans-05 | pass | fail | **stale** | unsupported content: mandatory attendance counselling, may trigger disciplinary proceedings that could lead to suspensio |
| amb-18 | pass | fail | **stale** | missing key facts (0% found) |
| ans-09 | fail | pass | **fixed** |  |
| ans-11 | fail | fail | **still fails** | declined an answerable question |
| cro-14 | fail | fail | **still fails** | missing key facts (0% found) |
| ans-01 | pass | pass | **still passes** |  |
| ans-03 | pass | pass | **still passes** |  |
| ans-04 | pass | pass | **still passes** |  |
| ans-06 | pass | pass | **still passes** |  |
| ans-07 | pass | pass | **still passes** |  |
| ans-08 | pass | pass | **still passes** |  |
| ans-10 | pass | pass | **still passes** |  |
| ans-12 | pass | pass | **still passes** |  |
| cro-13 | pass | pass | **still passes** |  |
| cro-15 | pass | pass | **still passes** |  |
| amb-16 | pass | pass | **still passes** |  |
| amb-17 | pass | pass | **still passes** |  |
| out-19 | pass | pass | **still passes** |  |
| out-20 | pass | pass | **still passes** |  |
| out-21 | pass | pass | **still passes** |  |
| gap-22 | pass | pass | **still passes** |  |
| out-23 | pass | pass | **still passes** |  |

`stale` means the expected facts are no longer in the documents: the eval case needs regenerating, the agent is not at fault. `broke` means the facts are still there and the agent now gets them wrong.
