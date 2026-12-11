# When Chrono added `quarter()`

[Chrono PR 1666](https://github.com/chronotope/chrono/pull/1666) added `Datelike::quarter()` and the `%q` date format. Apache Arrow's arithmetic crate already called `d.quarter()` through its own `ChronoDateExt` trait. With both methods in scope, the crate stopped compiling. [Arrow's incident report](https://github.com/apache/arrow-rs/issues/7196) · [Commitkin demo PR](https://github.com/commitkin/demo-chrono/pull/1)

[Download the one-page handout](demo/maintainer-demo.pdf)

## Production GitHub App check

The [Commitkin App check](https://github.com/commitkin/demo-chrono/pull/1/checks?check_run_id=149968725161) concluded **failure** on demo PR head `7c3d76b`. App ID `2043789` reported a downstream regression. Its [downstream Actions job](https://github.com/commitkin/demo-arrow-arith/actions/runs/48780899521/job/149968749159) passed all 181 tests on the base, then recorded the same compiler error twice on GitHub's proposed merge. The production check page and the [compiler log excerpt](demo/production/cargo.log) can be read signed out. [Exact SHAs and package evidence](demo/production/check.json)

## Cargo replay and fix control

Commitkin's Cargo driver ran the existing `cargo test --lib` suite from the published `arrow-arith 54.2.0` crate in a [separate, manually dispatched job](https://github.com/commitkin/demo-arrow-arith/actions/runs/48777901621/job/149958471066). A fresh container and build directory were used for each attempt.

| Chrono input | Arrow source | Observed result |
| --- | --- | --- |
| [PR parent, `07216ae`](https://github.com/chronotope/chrono/commit/07216ae8fdc29073969920cb4957793dd47565e4) | Published | [181 tests passed](demo/cargo/base.log) |
| [PR head, `d522b4b`](https://github.com/chronotope/chrono/commit/d522b4b0a9443f51ee4a3516af4ef0ec22cdc617) | Published | E0034 at `src/temporal.rs:92:36`, [first attempt](demo/cargo/candidate-1.log) and [repeat](demo/cargo/candidate-2.log) |
| [0.4.40 release](https://crates.io/crates/chrono/0.4.40) | Published | [Same E0034](demo/cargo/release-before-fix.log) |
| Same 0.4.40 archive | Arrow's [#7198 fix](https://github.com/apache/arrow-rs/pull/7198) applied | [181 tests passed](demo/cargo/release-after-fix.log) |

Both PR commits declare version **0.4.39**. Arrow's fix removed its two quarter methods and raised the Chrono minimum from 0.4.34 to **0.4.40**. The control applies the upstream Rust hunks to the published crate and the matching dependency change to Cargo's normalized manifest. It uses the real 0.4.40 archive on both sides of the Arrow fix. [Upstream fix commit](https://github.com/apache/arrow-rs/commit/01ea073ab94bfed410f4848514e77b2442b93ad9) · [Patch](demo/arrow-7198.diff)

A [local macOS Cargo replay](demo/local-cargo.log) independently matched all five outcomes using rustc 1.100.1, the same crate archives, and a fresh build directory for each attempt on `aarch64-apple-darwin`.

## Reproduce

With Python 3.12+, Docker configured for Linux amd64, curl and patch, run these commands from a clone of this repository.

```sh
python3 demo/replay.py /tmp/chrono-arrow-results
cat /tmp/chrono-arrow-results/summary.json
```

The script verifies the published Arrow archive against SHA-256 `64656a1e0b13ca766f8440752e9a93e11014eec7b67909986f83ed0ab1fe37b8`, compares the source and normalized manifest to this checkout, and packages each original Chrono Git revision. The 0.4.40 release archive has SHA-256 `1a7964611d71df112cb1730f2ee67324fcf4d0fc6606acbbe9bfe06df124637c`. [Published Arrow crate](https://crates.io/crates/arrow-arith/54.2.0) · [Published Chrono crate](https://crates.io/crates/chrono/0.4.40)

The runtime uses rustc and Cargo 1.100.1 on `x86_64-unknown-linux-gnu`, with the linux/amd64 image pinned by digest. The replay lock starts with Arrow's published lock, updates Chrono to 0.4.40 and adds its Windows-only dependency `windows-link 0.1.3` so offline resolution works for both historical PR snapshots. All existing non-Chrono package versions are preserved. The driver fetches the lockfile dependencies once, then compiles and runs offline. [Toolchain log](demo/cargo/toolchain.log) · [Lockfile change](https://github.com/commitkin/demo-arrow-arith/commit/5e6fb35)

The driver checks Cargo's selected source and version, verifies installed bytes against the packaged crate, and traces the compiler's actual dependency linkage. All five attempts recorded the same dependency fingerprint, `64c23d46fea4b5dfce04e425300a8cc6f5c0e780c710c2fdf47b56d068b2efe7`. The two candidate attempts also matched on package hash and compiler diagnostic. [Machine-readable observations](demo/cargo/summary.json) · [Commitkin Cargo driver](https://github.com/commitkin/commitkin/blob/1096dcfe33e487c86e158fa0881dcde2336f2568/runner/assets/cargo_suite.py)

Apache Arrow is distributed under the Apache License 2.0. [Upstream project](https://github.com/apache/arrow-rs) · [License](LICENSE.txt) · [Notice](NOTICE.txt)
