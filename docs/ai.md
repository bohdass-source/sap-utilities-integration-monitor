# Explanations and search

## Default: rules

Every explanation is built from the problem catalogue and the stored facts of the case. It works offline,
without a key, and is labelled "Regelbasierte Erklärung". Four question types are recognized: cause, missing
message, repetition, similar cases. For everything else the answer says that there is no evidence.

## Optional: a language model

| | Ollama | OpenAI |
|---|---|---|
| Runs | on your computer | external service |
| Switches | `AI_PROVIDER=ollama`, `OLLAMA_URL`, `OLLAMA_MODEL` | `AI_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL` **and** `AI_EXTERNAL_ENABLED=true` |
| Used when | staff chooses the model for this question | the same |

The model may phrase the hypothesis and one to five checking steps. It does not see or decide anything else:

- It receives the type of process, the error category, the facts with identifiers removed, evidence under
  aliases (`E1`, `E2`), excerpts of runbooks and the question. No messages or traces.
- Credentials, e-mail addresses, telephone numbers, IBAN, MaLo, MeLo and meter numbers and identifiers of this
  application are removed from the question and the facts by patterns. **Patterns do not recognize names or
  addresses, and they can miss unusual notations.** Do not write any into a question for an external model.
- The number of simultaneous model calls is limited. If all are in use, rules answer at once and say why.
- It has no tools and no access to database, network or shell.
- The answer has to match a schema. Unknown fields, unknown evidence or unknown runbooks lead to the rule
  based explanation, with the reason shown. The same happens on timeouts and errors, and if the case has no
  evidence at all.
- Facts, team, status and "should it be repeated?" always come from rules.
- Provider, model, prompt version, duration, token counts and source ids are stored; the prompt is not.

A valid reference proves that the source exists. It does **not** prove that the sentence is true. The user
interface therefore asks people to check the evidence before they act.

### Local run on 2026-12-27

`qwen3.5:4b` with Ollama 0.34.4 on an Apple M4, 16 GB, nine incidents of the quick profile, one question each.

| | |
|---|---|
| Answers from the model | 8 of 9. The ninth case has no evidence, so rules answered |
| Rejected by validation | 0 |
| Duration | 7.7 to 10.8 seconds |
| Tokens per answer | 295 to 401 in, 189 to 282 out |

The run led to two corrections: the model wrote aliases like "unter E1" into its text (they are now replaced
by the real evidence id), and it mixed in causes from runbooks that only shared words with the case (it now
receives only the runbook of the recognized rule). What remains: some steps are generic or refer to
"documentation" that does not exist. The texts were read once but not rated systematically, so this run shows
that the connection and the safeguards work, not that the content is good.

OpenAI was tested with local doubles only. No request was ever sent.

## Search

Runbooks and the archive of 200 invented solved cases are searched with PostgreSQL full text search in
German. A runbook has to contain at least a third of the words of the question, otherwise it is not offered.

Optionally, `SEMANTIC_SEARCH_ENABLED=true` with `OLLAMA_URL` adds a search by meaning with the local model
`bge-m3` (1024 dimensions, pgvector, exact comparison, no index needed for 50 runbooks). Vectors are created
only on command:

```bash
docker compose exec -T api python -m app.cli knowledge embed
```

Both result lists are merged by rank. If the model cannot be reached, full text search answers alone.
Semantic search is used by the runbook search only, not by the explanation of a case. After a change of the
embedding model, run the command with `--all` and determine the distance limit again.

## Evaluation

`fixtures/eval/runbook_questions.json` has 42 questions written by hand with known answers. The two limits
were chosen on 12 calibration questions. The values below come from the other 30, which were not used for
tuning: 22 with an answer and 8 without one. Measured on 2026-12-27.

```bash
docker compose exec -T api python -m app.cli knowledge evaluate
```

| | Full text (default) | Full text and meaning (`--semantic`, bge-m3) |
|---|---|---|
| Hit@1 | 0.364 | 0.500 |
| Hit@3 | 0.591 | 0.773 |
| Correct refusal, 8 questions | 0.500 | 0.375 |
| Links to an existing, valid runbook | 46 of 46 | 62 of 62 |

How to read this:

- Search by meaning finds more, but offers something unsuitable more often. With 8 questions, one answer is
  12.5 percentage points, so the refusal values are only a rough indication.
- On the calibration questions both modes refused 4 of 4. The test part shows that the limits do not
  generalize well. They were **not** adjusted afterwards, because that would make the test part worthless.
- Weak spots are everyday words ("neu", "einrichten") and German compounds such as "Kundendaten".
- This measures the free search. In a case, the runbook is chosen by the recognized rule and not by search.
- Same author for runbooks and questions, so real users would probably find less.
