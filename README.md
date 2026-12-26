# CF Test Build

Internal CounterFlame test-build packaging. The build produces an arm64 `CounterFlame.dylib` that writes `[CF] loaded` to stderr only when the main bundle identifier is `com.ScarletWork.CounterFlame`. The repack step works on a copy of the source IPA, adds the dylib load command only when existing `__TEXT` section slack is sufficient, preserves the original `LC_CODE_SIGNATURE` command and file size, and does not sign the result.

## Build the dylib

Use macOS with Xcode, Theos, and `iPhoneOS16.5.sdk` installed under `$THEOS/sdks/`:

```sh
export THEOS="$HOME/theos"
make
```

The output is `.theos/obj/arm64/CounterFlame.dylib`.

## Repack the test IPA

Place the untouched original at `/work/base/CounterFlame.ipa`, then run:

```sh
python3 tools/repack.py
```

The script copies the input into `/work/build`, extracts the copy to `Payload/CounterFlame.app/`, installs the dylib under `Frameworks/`, patches and verifies the Mach-O executable, and writes `/work/out/CounterFlame-modded.ipa` with `Payload/` as the first ZIP entry. It refuses a non-empty `/work/build` directory rather than deleting its contents. To use another location, pass `--input`, `--dylib`, and `--work-root`.

The Mach-O patcher requires a little-endian thin arm64 executable with `MH_MAGIC_64`, a `__TEXT` section boundary, and enough existing load-command slack. It never moves `__LINKEDIT` or file contents, never removes `LC_CODE_SIGNATURE`, and fails instead of guessing when slack is insufficient. `tools/verify_macho.py` checks the header, command count and sizes, unchanged original load commands, unchanged file size, signature command, and untouched bytes outside the slack region.

## GitHub Actions delivery

The `macos-15` workflow builds the arm64 dylib and runs the Mach-O patcher self-test on pushes and pull requests. A manual workflow run downloads and verifies the base IPA, builds the unsigned test IPA, and uploads it as the single `CounterFlame-modded-IPA` Actions artifact with 1-day retention. Download it from the Artifacts section of the workflow run. The roughly 2.6 GB artifact uses GitHub Actions storage while retained; no Cloudflare account, R2 bucket, or paid storage service is required. When the IPA is not available in a run, the workflow uploads the dylib artifact instead.

Configure these GitHub Actions repository variables, or provide them as inputs when manually dispatching the workflow:

- `CF_BASE_IPA_URL`: HTTPS URL for the original IPA.
- `CF_BASE_IPA_SHA256`: expected 64-character SHA-256 of that exact IPA.

For a private base-IPA URL, place `CF_BASE_IPA_URL` and `CF_BASE_IPA_SHA256` in repository secrets instead. A manual workflow run can override them with `ipa_url` and `ipa_sha256`. The workflow hashes the source URL and checksum into the cache key, rechecks cached bytes, and downloads only on a cache miss or checksum mismatch. The IPA build is skipped when no source URL is configured; the original IPA is never committed.

## Install the unsigned IPA

The output is intentionally unsigned. Import it into ESign, sign it, then install it. With TrollStore, signing is not needed. The retained `LC_CODE_SIGNATURE` command and signature blob are not a valid signature after the executable is patched; the app must be signed by the installation method before use.
