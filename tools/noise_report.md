# Voice command noise test

Method: Li et al. 2022 (occupational noise vs voice recognition), applied to our Vosk grammar.
6 TTS voices x 13 command phrases + 10 chatter lines. Noise is synthetic (stand-ins for real job-site recordings). SNR = speech vs noise loudness; 0 dB = equally loud.

| Condition | Command accuracy | False triggers on chatter |
|---|---|---|
| clean | 78/78 (100%) | 0/60 |
| white 10dB | 78/78 (100%) | 1/60 |
| white 5dB | 75/78 (96%) | 10/60 |
| white 0dB | 33/78 (42%) | 6/60 |
| white -5dB | 0/78 (0%) | 0/60 |
| drill 10dB | 78/78 (100%) | 0/60 |
| drill 5dB | 73/78 (94%) | 5/60 |
| drill 0dB | 16/78 (21%) | 0/60 |
| drill -5dB | 0/78 (0%) | 0/60 |
| saw 10dB | 78/78 (100%) | 0/60 |
| saw 5dB | 76/78 (97%) | 1/60 |
| saw 0dB | 68/78 (87%) | 3/60 |
| saw -5dB | 47/78 (60%) | 1/60 |
| hammer 10dB | 78/78 (100%) | 0/60 |
| hammer 5dB | 78/78 (100%) | 0/60 |
| hammer 0dB | 77/78 (99%) | 0/60 |
| hammer -5dB | 77/78 (99%) | 0/60 |
| generator 10dB | 78/78 (100%) | 0/60 |
| generator 5dB | 78/78 (100%) | 0/60 |
| generator 0dB | 78/78 (100%) | 0/60 |
| generator -5dB | 78/78 (100%) | 0/60 |

## Accuracy by noise level (all noise types)

| SNR | Accuracy |
|---|---|
| 10 dB | 100% |
| 5 dB | 97% |
| 0 dB | 70% |
| -5 dB | 52% |

## Per command (noisy conditions only)

| Command | Accuracy |
|---|---|
| SEND_CLAUDE | 75% |
| ASK_QUESTION | 75% |
| GO_HOME | 77% |
| CANCEL | 80% |
| DELETE | 82% |
| OPEN_APP | 82% |
| RECORD | 82% |
| SEND_SLACK | 84% |

## Wrong command fired (said -> heard, count)

- DELETE -> RECORD: 1
- SEND_CLAUDE -> SEND_SLACK: 1

## Chatter that fired a command (line -> command, count)

- "send me the drawings" -> SEND_CLAUDE (heard "send to claude"): 9
- "go ahead and pull the wire" -> GO_HOME (heard "go home"): 7
- "open the panel cover" -> OPEN_APP (heard "open app"): 5
- "we need a new box here" -> GO_HOME (heard "leave app"): 3
- "close that junction box" -> CANCEL (heard "cancel"): 2
- "send me the drawings" -> GO_HOME (heard "leave app"): 1
