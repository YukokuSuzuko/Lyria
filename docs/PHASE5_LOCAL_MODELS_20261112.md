# dev5 local models checkpoint and recovery record (2026-11-12)

## Current contract

Every automatic alignment executes fixed UVR separation first. A manually selected file called vocals does not bypass it. No trusted-stem exception or automatic cached-stem reuse is authorized. 4B draft generation and later alignment separate independently again. Source audio is read-only; outputs live in a separate cache with source/output hashes, exact sample counts and `project_seconds = offset_seconds + stem_sample / sample_rate`. Structural mapping is not a guarantee of acoustic onset accuracy or perfect accompaniment removal.

Alignment uses complete sung original text. The UI choices are “使用时间轴上的歌词” and “使用已关联的原文歌词”; translations are not acceptable, and missing associations must stop. Standard first-time original-TXT import is handled by the separately integrated source_import seed flow, never by manufacturing Translation records.

4B uses independent Qwen ASR, not the aligner. It creates an unreviewed draft bound to document/revision/source/window. The person listens, corrects words and line breaks, and explicitly confirms the original text before alignment. Draft text never becomes a default setting or silently overwrites main lyrics. New candidate lines have stable IDs, source_asr roles and no fake translations. Missing/invalid timing remains missing. No owner confirmation or singing accuracy is inferred from automated fixture confirmation.

Model tasks belong to the application. Dialog close does not cancel; reopening observes the same task. Explicit pause/resume preserves the captured model/source/cache request. Download speed uses actual fresh bytes and monotonic time, unknown ETA stays unknown. Incremental body reads and owned-socket cancellation address both slow-drip and stalled streams; connection/DNS/header phases may still wait for network/OS timeouts. Application exit joins its task, and incomplete process cleanup must remain an error rather than a false success.

## Sources, locations and permission boundary

- Aligner: official Hugging Face or independently verified official ModelScope fixed snapshot; the selection really affects its URL. Offline import verifies the same hashes.
- UVR: official GitHub only, or offline import. ASR: official Hugging Face only, or offline import. Selecting ModelScope for the aligner does not change these separate, clearly labeled sources. No unverified mirror or hidden fallback.
- Runtime dependencies: official PyTorch CPU/cu128 index and PyPI, wheels only. Explicit install/repair creates a **new** environment; no modification of existing environments.
- Runtime path is user-selected; a workspace-relative example is `runtime/python312/Scripts/python.exe`. The validated environment remains separate from the editor and is not included in the source package.
- Model cache is separately user-selected; a workspace-relative example is `cache/models-v1`. An example path is not a claim that its contents already exist or are verified.
- Three models: Qwen forced aligner 1,847,235,286 bytes, UVR 66,759,214 bytes, Qwen ASR 1,576,379,761 bytes. All files must match pinned SHA-256 before activation.
- No online AI request, key read, audio upload, model-repository executable code or silent download during inference. See [UVR attribution](UVR_MODEL_ATTRIBUTION.md) for weight/license limitations and dependency disclosures.

## Actual evidence and what it does not prove

Evidence resides beside the worktrees in `phase5-evidence-20261112/models`. Full new official installation succeeded in 1301.532 s: Python 3.12.15, Torch 2.9.1+cu128, Transformers 5.22.2, ONNX Runtime 1.23.2, RTX 4070 Ti SUPER; 74 installed packages occupying 5,724,604,187 bytes on disk. This is measured environment size, not cumulative download traffic; failed/retried downloads and protocol overhead were not completely metered. Actual Torch/ORT matrix operations and pip check passed. The first new install failed a torch wheel SHA check and its INCOMPLETE directory remains untouched. No old incomplete wheel or site-packages copy was reused.

Historical pre-recovery receipts preserve real GPU/CPU separation of three authorized 12-second excerpts, independent ASR of synthetic English speech and one Japanese excerpt, required-separation to alignment/candidate/apply/undo, explicit test-only draft confirmation, real official HTTPS download pause/206 resume, and actual cancellation. Japanese lyrics have no manually annotated reference. Synthetic speech alignment still leaves its middle sentence untimed rather than fabricating timestamps.

### Source-recovery incident

An assistant-authored newline-normalization command opened modified files with `w` before reading them, truncating 23 uncommitted source/test/doc files in the isolated dev5 model tree. This was promptly reported; the original tree was frozen and fully copied with pyc and evidence to a separate recovery snapshot. Other integration trees, existing environments, model weights and user media were unaffected. The fault tree is not used as an implementation.

The recovered implementation uses readable source, not embedded pyc. Some modules were reconstructed from retained full excerpts, fixed baseline and static bytecode; two review copies had matching earlier SHA hashes. These are not all byte-identical restorations. Independent catalog recovery caught a missing tokenizer entry and restored all eight ASR files. All rebuilt behavior requires fresh tests. Fresh receipts use `recovery-*`; older receipts are historical evidence, not acceptance of rebuilt code.

Independent review also found (and recovery preserves fixes for) slow-drip cancellation beyond a block-read timeout, Windows shutdown-alone failing to wake a stalled read, implicit CPU nodes in a CUDA separator session, and installer cleanup blocking on a descendant-held pipe. Actual separator sessions now request CUDA only with CPU EP fallback disabled. ORT may list an internally registered CPU provider; configuration and real execution are recorded rather than misreading that listing. The first installer fix bounded the error while cleanup remained unconfirmed; the later suspended-Job ownership fix below supersedes that limitation for the tested paths. Unconfirmed cleanup still must not mark an environment ready.

## Remaining gates

This checkpoint does **not** declare all of Phase 4 complete. Owner/native Windows final visual acceptance, final packaged-worker execution, representative multi-language singing accuracy, manual onset/end labels, separation listening quality, Chinese/Korean song samples, long-song segmentation and full redistribution compliance remain separate gates. Any untimed/low-confidence row remains visible and requires review. The final acceptance receipt distinguishes unit contracts, true model inference, network acquisition, installation and unperformed human review.


## Final recovery validation additions

The process boundary was strengthened beyond merely reporting orphan-pipe errors. Windows tasks now begin **CREATE_SUSPENDED**, enter an unnamed kill-on-close Job Object before any venv redirector can run, then resume only the newly created process's initial thread(s), and finally release the command gate. Job assignment failure never releases the command. Actual tests hold handles to their own synthetic descendant and verify it exited, including an intentionally delayed assignment that reproduced the earlier redirector race. They never enumerate or terminate unrelated Python processes. `recovery-suspended-job-regression.txt` records 57 core tests; the independent reviewer also passed 10 scenarios, including the same delayed-assignment counterexample, held-child-handle exit checks, assignment/resume failure and an unaffected separate sentinel. These are safety tests, not final package or foreground acceptance.

The selected venv flag is parsed like a key/value config, not matched as a spacing-sensitive substring. Only one explicit false system-site flag is accepted. Actual Torch/Transformers/NumPy/librosa/ORT module origins are checked inside the selected environment and recorded by the runtime probe. Final code hashes are in `recovery-final-code-manifest.json`.

Fresh rebuilt-source inference receipts: GPU separation of three 12-second samples 7.937 / 7.016 / 6.625 s, CPU same first excerpt 12.125 s. Independent ASR was rerun on English speech and Japanese singing; no human singing ground truth is claimed. Final process-boundary retries and the standard original-TXT Bridge flow have separate final receipts. Earlier test-harness signature mistakes and the temporary package-origin import-name scoping failure are preserved, not relabeled as successful product tests.

## Fresh official network checks on frozen integration fdb8534

`recovery-official-uvr-task-result.json` records the production downloader with real official GitHub HTTPS traffic and offscreen native Qt task lifecycle. Closing did not cancel; reopening observed the same task. Explicit pause retained the partial, then resume sent `Range: bytes=13780-` and received HTTP **206**. The completed file was **66,759,214 bytes**, SHA-256 `317554b07fe1ea5279a77f2b1520a41ea4b93432560c4ffd08792c30fddf9adc`, verified before publication. This was a real complete UVR acquisition/resume pass, not merely a localhost mock; it does not validate every network/CDN or native visual behavior.

`recovery-official-small-downloads.json` separately records HF and ModelScope selection against their respective fixed aligner URLs. Each downloaded the pinned **9,419-byte README** with HTTP 200 and the expected SHA-256, deliberately stopped before requesting a second file, and published **no usable model**. This proves source selection and those small-file routes only. It is not a new complete Qwen/ASR download or large-weight resume result, and it does not silently replace an unsuccessful provider route with another source.

`recovery-standard-original-import-result.json` records the standard original-TXT Bridge flow through real required separation/alignment, explicit apply and exact undo in **17.031 s**, preserving three source_import seeds when only two received valid times. `recovery-real-4b-confirmed-result.json` records ASR output with explicit test-only confirmation through alignment in **15.921 s**, producing new unbound candidates and keeping the middle line untimed. `recovery-real-separation-cancel.json` records one real CPU-model cancellation at **0.062 s** after the request with all recorded owned launchers exited; it is not a universal latency guarantee. These recovered-core/offscreen receipts do not replace the final integrated, packaged or owner-visual gates above.
