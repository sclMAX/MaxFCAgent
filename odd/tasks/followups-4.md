# Follow-ups 4: the small items left by follow-ups 3

Close the follow-ups recorded in `odd/tasks/followups-3.md` L7. Branch `fix/followups-4` from main `fcbcbd4`.

## Specs

- S1 (review R3-001 of follow-ups 3): after a restart, the saved effort is checked and sent against the effort levels the agent offers once the saved model is set: the chat sends the saved model, waits for the agent's answer (its updated config options), then checks and sends the saved effort. Without a model to send, everything is sent at once, as today.
- S2 (review R4-002): a model or effort pick is saved in the preferences only once the agent's answer shows it as the option's current value; a pick the agent rejects or changes is not saved.
- S3 (review R3-002): "model first" also recognizes the model option by its id `model`, as the mode lock does for `mode`.
- S4 (review R4-001/R3-003): the "(while staging it in the temporary folder ...)" suffix is added to an exporter's OSError only when it means the staging file system is full (ENOSPC, EDQUOT); other exporter OSErrors keep the plain message.

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1-S3 | worker: `chat/controller.py`, its host tests | next commit |
| T2 | S4 | inline: `tools/safe_write.py`, `tests/freecad/test_inplace_writes.py` | 62eba1a |
| T3 | all | inline: docs, suites, review, PR | |

## Log

- L1: User, verbatim: "vamos por estosSeguimientos chicos que quedaron, en odd/tasks/followups-3.md:" (the three items of the previous reply: the saved effort checked against the initial model's levels, picks saved before the agent confirms, the staging suffix on any exporter OSError; S3 is the fourth item recorded in followups-3 L7).
- L2: T2 inline: RED (EACCES and an errno-less OSError got the staging suffix), GREEN test_inplace_writes ran=16 OK.
- L3: T1 (worker): `_unsaved` waits for an answer showing the pick current before `save_pick` (a newer pick replaces an older one; a failed set_config_option request or a dropped process clears it); `_send_picks` sends the model alone and the rest after the next config options answer, re-checked; model recognized by category or id. 4 existing tests now answer the model before asserting the effort. Host 878 OK. Residual: a failed set_config_option clears all waiting saves (the client does not say which request failed).
