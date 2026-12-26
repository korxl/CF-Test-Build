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

## GitHub Actions and Cloudflare R2

The `macos-14` workflow builds the dylib and runs the Mach-O patcher self-test on pushes and pull requests. The dylib is uploaded as an Actions artifact for 1 day. A manual workflow run downloads and verifies the base IPA, builds the unsigned IPA, and uploads it to R2; the 2.6 GB output is not stored as a GitHub Release asset or Actions artifact.

Create an R2 account at [Cloudflare sign-up](https://dash.cloudflare.com/sign-up), create a bucket, and make an S3 API token scoped to that bucket with object read/write access. Configure these GitHub Actions values:

Repository variables:

- `R2_ACCOUNT_ID`: Cloudflare account ID.
- `R2_BUCKET`: the R2 bucket name.
- `R2_PUBLIC_BASE_URL` (optional): a public bucket URL or custom domain. If omitted, the workflow produces a private, presigned download URL that expires in 7 days.
- `CF_BASE_IPA_URL`: HTTPS URL for the original IPA, if not supplied as a manual workflow input.
- `CF_BASE_IPA_SHA256`: expected 64-character SHA-256 of that exact IPA.

Repository secrets:

- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`

For a private base-IPA URL, place `CF_BASE_IPA_URL` and `CF_BASE_IPA_SHA256` in secrets instead. A manual workflow run can override them with `ipa_url` and `ipa_sha256`. The workflow hashes the source URL and checksum into the cache key, rechecks cached bytes, and downloads only on a cache miss or checksum mismatch.

The output is uploaded to `counterflame/test-build/CounterFlame-modded.ipa` and replaced on subsequent manual runs. The download link and output SHA-256 appear in the workflow run summary. R2 supports objects up to 5 TiB and has no egress fee; its published free tier includes 10 GB-month of storage, with usage beyond included amounts billed under current pricing. Cloudflare's managed `r2.dev` URLs are rate-limited for testing; a custom domain is preferable for repeated downloads. See [R2 limits](https://developers.cloudflare.com/r2/platform/limits/) and [R2 pricing](https://developers.cloudflare.com/r2/pricing/).

Do not commit the original IPA or R2 credentials to the repository.

## Install the unsigned IPA

The output is intentionally unsigned. Import it into ESign, sign it, then install it. With TrollStore, signing is not needed. The retained `LC_CODE_SIGNATURE` command and signature blob are not a valid signature after the executable is patched; the app must be signed by the installation method before use.
