# Pronunciation accuracy calibration (2026-12-31)

The existing offline English-phone Wav2Vec2 CTC model and CMUdict reference remain unchanged. There is no extra neural network, audio upload to cloud, or API key. The new scorer estimates *pronunciation accuracy*, not fluency, stress, prosody, intelligibility, certification, or native-accent identity.

## Human-rated pilot

Source: [SpeechOcean762](https://arxiv.org/abs/2104.01378) (Zhang et al., Interspeech 2021, CC BY 4.0), [dataset mirror](https://huggingface.co/datasets/mispeech/speechocean762). 5,000 utterances from 250 Mandarin-speaking English learners, rated by five experts. We requested 72 train and 48 test recordings from the official disjoint speaker splits, spread across score bins and capped at 3 utterances/speaker. 65 train recordings succeeded (32 speakers, 386 aligned word labels); 48 test recordings succeeded (24 speakers, 293 aligned word labels). Seven train records were skipped due to service or reference errors. This stratified pilot is not a representative population sample.

Audio downloaded from the public research corpus was passed to the already-running local pronunciation service, then discarded. The JSONL cache contains only public corpus annotations and derived acoustic metrics (no user recordings). The scoring coefficients are recorded in `src/pronunciation/calibration/accuracy-v2.json` with model ID/revision, split counts and error metrics. A nonnegative regularized regression on quality-oriented acoustic features was fitted on the training split; regularization was selected via four speaker-group folds within train. The official test split was not used to fit the coefficients.

| Metric (held-out) | Word, n=293 | Sentence, n=48 |
|---|---:|---:|
| Deployed calibrated estimation MAE /100 | 14.46 | 14.95 |
| Compatible-phone-only baseline MAE /100 | 25.53 | 15.85 |
| Deployed calibrated Pearson r | 0.412 | 0.659 |
| Compatible-phone-only Pearson r | 0.374 | 0.595 |
| Training-mean baseline MAE /100 | 18.04 | 20.35 |

The uncapped v1 baseline (word MAE 13.89, Pearson 0.441) incorrectly ranked an independently corroborated IH/IY contrast above a weak correct example. V2 adds a proportional cap of 70 points times the fraction of corroborated substitutions, preserving tolerance for weak evidence and requiring meaningful contrasts to affect the grade. The table reports the deployed guarded v2 metrics.

The pilot rule (Pearson >= 0.40, MAE <= 18, and improves on train-mean MAE) passed at both levels. That is an **engineering pilot**, not proof of educational-standard or Vietnamese-specific validation. Report uncertainty, coverage and per-word score separately. No numeric score is awarded when too much of the reference is absent.

## Less rigid feedback

- Weak but compatible emissions contribute partial positive evidence rather than a hard error.
- Explicit contextual variants are treated as compatible only when supported: central vowel, short O dialect vowel, plausible post-vocalic glottal T. These do not merge meaningful contrasts such as TH/T or IH/IY.
- Teacher-calibrated accuracy is continuous; model confidence and diagnosis remain separate. A suspected substitution requires independent decoder and local forced-alignment corroboration.
- Missing words are shown separately; a low-confidence word is not a confirmed learner error.

## Reproduce locally

Run the test corpus against the baseline local service (port 8801); each audio is processed sequentially. Public-corpus download requires network; actual student assessment does not.

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_pronunciation_calibration --train 72 --test 48 --out baseline-v1.jsonl
.\.venv\Scripts\python.exe -m scripts.fit_pronunciation_calibration .runtime/pronunciation/calibration/baseline-v1.jsonl src/pronunciation/calibration/accuracy-v2.json
```

Next: larger representative validation (all official test rows), Vietnamese-accent corpus and independent teacher agreement. The published [L2-ARCTIC corpus](https://psi.engr.tamu.edu/l2-arctic-corpus/) has Vietnamese speakers with expert phoneme annotations and may support a separate diagnostic benchmark, but it does not establish a 0–100 accuracy scale by itself. Fluency/stress/prosody should use separate measured features and target-specific human labels.
