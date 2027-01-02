# Changelog

## [0.15.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.14.0...v0.15.0) (2027-01-02)


### Features

* **skills:** add the pr-automerge-check skill and PR Merge Check agent ([#341](https://github.com/DevSecNinja/ai-toolkit/issues/341)) ([5d94fc5](https://github.com/DevSecNinja/ai-toolkit/commit/5d94fc567f86e6f4321c072c06d53d4d2b177d1b))


### Bug Fixes

* **scripts:** stop piping into grep -q under pipefail (SC2337) ([#349](https://github.com/DevSecNinja/ai-toolkit/issues/349)) ([e9ae523](https://github.com/DevSecNinja/ai-toolkit/commit/e9ae52361946d6b105c53e0af849f1c2b5a718cf))

## [0.14.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.13.1...v0.14.0) (2026-12-26)


### Features

* **conventions:** point at the scoped pre-commit tests ADR ([#325](https://github.com/DevSecNinja/ai-toolkit/issues/325)) ([99234c5](https://github.com/DevSecNinja/ai-toolkit/commit/99234c534d85ee40559e38b9d9e1dbd8f027aa6f))
* **site:** publish the Cowork page on Cloudflare Pages ([#327](https://github.com/DevSecNinja/ai-toolkit/issues/327)) ([907460c](https://github.com/DevSecNinja/ai-toolkit/commit/907460ce2fe28473e59e5619a142ffaacc394911))
* **skills:** add the dozzle-log-review skill ([#331](https://github.com/DevSecNinja/ai-toolkit/issues/331)) ([d52245e](https://github.com/DevSecNinja/ai-toolkit/commit/d52245e92f6b3f9dbe282a8980fb951b8378a7bb))
* **skills:** add the renovate-feature-radar skill ([#321](https://github.com/DevSecNinja/ai-toolkit/issues/321)) ([3e1e6c2](https://github.com/DevSecNinja/ai-toolkit/commit/3e1e6c2b9d74da8f58857995d7b9fcb603e1a412))
* **skills:** add the untappd-exporter skill ([#332](https://github.com/DevSecNinja/ai-toolkit/issues/332)) ([5cfbb0d](https://github.com/DevSecNinja/ai-toolkit/commit/5cfbb0d2a3b4bb28256b0067d021bb6dc4f6ebaf))


### Bug Fixes

* **instructions:** keep writing-style independent of the humanizer skill ([#316](https://github.com/DevSecNinja/ai-toolkit/issues/316)) ([6b85f1b](https://github.com/DevSecNinja/ai-toolkit/commit/6b85f1bba94d1335b4f07e2a319c74d3889d1b67))
* **skills:** close dozzle-log-review gaps from the [#331](https://github.com/DevSecNinja/ai-toolkit/issues/331) review ([#336](https://github.com/DevSecNinja/ai-toolkit/issues/336)) ([eb65b8f](https://github.com/DevSecNinja/ai-toolkit/commit/eb65b8f972356b90dc42d68a7d9ccff3e1f1452b))

## [0.13.1](https://github.com/DevSecNinja/ai-toolkit/compare/v0.13.0...v0.13.1) (2026-12-07)


### Bug Fixes

* **conventions:** an errored Copilot review doesn't count as a review ([9feb77c](https://github.com/DevSecNinja/ai-toolkit/commit/9feb77c8057c1ef0ee64bd2ccaf3d3e5dadb9d68))

## [0.13.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.12.0...v0.13.0) (2026-12-07)


### Features

* **skills:** add generic sops-secrets skill ([#299](https://github.com/DevSecNinja/ai-toolkit/issues/299)) ([c7ffd68](https://github.com/DevSecNinja/ai-toolkit/commit/c7ffd689a8d73e7aa486805bd6274d5a0f0803bc))
* **skills:** add Home Assistant release-review and blueprint-update skills ([#287](https://github.com/DevSecNinja/ai-toolkit/issues/287)) ([0ba3d4f](https://github.com/DevSecNinja/ai-toolkit/commit/0ba3d4f571a09f3d650bfac0dd9c33f1dd75d2ea))


### Bug Fixes

* **ci:** drop the workflow-level write grant from config-sync ([#302](https://github.com/DevSecNinja/ai-toolkit/issues/302)) ([76cfd3c](https://github.com/DevSecNinja/ai-toolkit/commit/76cfd3c65bc459d5f4ba1df57eb40132f24a835f))
* **ci:** greet first issues only, without pull_request_target ([#292](https://github.com/DevSecNinja/ai-toolkit/issues/292)) ([e7ede15](https://github.com/DevSecNinja/ai-toolkit/commit/e7ede151196d122e903a6a379b41fb462576b492))

## [0.12.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.11.1...v0.12.0) (2026-11-23)


### Features

* **skills:** vendor SHA-pinned Humanizer ([#249](https://github.com/DevSecNinja/ai-toolkit/issues/249)) ([cd8f83a](https://github.com/DevSecNinja/ai-toolkit/commit/cd8f83a2b3afcee9abb961053fc7011b452a39c0))


### Bug Fixes

* **hooks:** keep test fixtures from rewriting a worktree's shared git config ([#252](https://github.com/DevSecNinja/ai-toolkit/issues/252)) ([6a4be95](https://github.com/DevSecNinja/ai-toolkit/commit/6a4be953c9dfbb909abd0e905a1c0b1e26fe58d4))
* **instructions:** require Lefthook only where the repo configures it ([#263](https://github.com/DevSecNinja/ai-toolkit/issues/263)) ([b4ff3e4](https://github.com/DevSecNinja/ai-toolkit/commit/b4ff3e46fb36f271b5c6ea9a25af836c3bc6b2d1))

## [0.11.1](https://github.com/DevSecNinja/ai-toolkit/compare/v0.11.0...v0.11.1) (2026-11-15)


### Bug Fixes

* **hooks:** run the pre-commit hooks natively on Windows ([#243](https://github.com/DevSecNinja/ai-toolkit/issues/243)) ([955d48c](https://github.com/DevSecNinja/ai-toolkit/commit/955d48c57af46975876b0c31acdcecdb92fc07e6))
* keep committed external skills through APM Materialize ([#240](https://github.com/DevSecNinja/ai-toolkit/issues/240)) ([c7cc7a2](https://github.com/DevSecNinja/ai-toolkit/commit/c7cc7a2938b4f0f47066a80fb59eaae0ba64222f))

## [0.11.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.10.0...v0.11.0) (2026-11-13)


### Features

* **hooks:** let git-push-approval allow feature-branch pushes ([#230](https://github.com/DevSecNinja/ai-toolkit/issues/230)) ([c2bed29](https://github.com/DevSecNinja/ai-toolkit/commit/c2bed29bfed6043607b284dd28de541fe1b3297a))

## [0.10.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.9.1...v0.10.0) (2026-11-13)


### Features

* add cloudflare security-audit skill ([#226](https://github.com/DevSecNinja/ai-toolkit/issues/226)) ([b2945ba](https://github.com/DevSecNinja/ai-toolkit/commit/b2945ba6777172d9d2f2ee8da6aedae8525cbc5a))
* **security:** add SkillSpector severity gate with reviewed acceptances ([#215](https://github.com/DevSecNinja/ai-toolkit/issues/215)) ([c22e17a](https://github.com/DevSecNinja/ai-toolkit/commit/c22e17a612051db2d1940b2b7a97edcbd2891207))


### Bug Fixes

* **hooks:** make git-push-approval hook work with macOS Bash 3.2 ([#222](https://github.com/DevSecNinja/ai-toolkit/issues/222)) ([8b99a82](https://github.com/DevSecNinja/ai-toolkit/commit/8b99a8241a2e1154ba1058164e719495666e3c13))
* restore the review gate for external APM primitives ([#214](https://github.com/DevSecNinja/ai-toolkit/issues/214)) ([a398c92](https://github.com/DevSecNinja/ai-toolkit/commit/a398c92fd754f70008a3adbfeda83f7080816339))

## [0.9.1](https://github.com/DevSecNinja/ai-toolkit/compare/v0.9.0...v0.9.1) (2026-11-11)


### Bug Fixes

* remove ai-toolkit self-dependency that breaks installs ([#208](https://github.com/DevSecNinja/ai-toolkit/issues/208)) ([6339fc1](https://github.com/DevSecNinja/ai-toolkit/commit/6339fc18e02846c1850a6dae3f8a4c5967e08e37))

## [0.9.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.8.0...v0.9.0) (2026-11-10)


### Features

* **deps:** update dependency apm-cli ( 0.23.1 ➔ 0.24.0 ) [automerge] ([#63](https://github.com/DevSecNinja/ai-toolkit/issues/63)) ([cd8eab7](https://github.com/DevSecNinja/ai-toolkit/commit/cd8eab7d5bc0a308eb99f22ee288d5e5c27f0dac))
* **deps:** update dependency apm-cli ( 0.24.1 ➔ 0.25.0 ) [automerge] ([#70](https://github.com/DevSecNinja/ai-toolkit/issues/70)) ([46fbd29](https://github.com/DevSecNinja/ai-toolkit/commit/46fbd291c0be977506ade4cc9bd69a1d8bb90e00))
* **deps:** update dependency apm-cli ( 0.25.0 ➔ 0.26.0 ) [automerge] ([#75](https://github.com/DevSecNinja/ai-toolkit/issues/75)) ([096b37e](https://github.com/DevSecNinja/ai-toolkit/commit/096b37e813783ec8b1d33e86b305cd5aa057af65))
* **deps:** update dependency apm-cli ( 0.26.0 ➔ 0.27.0 ) [automerge] ([#97](https://github.com/DevSecNinja/ai-toolkit/issues/97)) ([f2a0f02](https://github.com/DevSecNinja/ai-toolkit/commit/f2a0f02279b092f76919afdad0cfa6dd8265feac))
* **github-release:** update release jdx/mise ( v2026.6.14 ➔ v2026.7.0 ) [automerge] ([#73](https://github.com/DevSecNinja/ai-toolkit/issues/73)) ([5cd395f](https://github.com/DevSecNinja/ai-toolkit/commit/5cd395fb083265919c21bb079fb50c2914c053a3))
* **github-release:** update release jdx/mise ( v2026.7.18 ➔ v2026.8.0 ) [automerge] ([#94](https://github.com/DevSecNinja/ai-toolkit/issues/94)) ([9e66c3d](https://github.com/DevSecNinja/ai-toolkit/commit/9e66c3deb632c9e899c84c6f0cc7d8ea2cc9679b))
* **hooks:** require human approval before git push ([#81](https://github.com/DevSecNinja/ai-toolkit/issues/81)) ([4c3a9ab](https://github.com/DevSecNinja/ai-toolkit/commit/4c3a9abd689eb50661e7bed1ecf0a0accd35e690))
* **instructions:** require authorization for untrusted repositories ([#181](https://github.com/DevSecNinja/ai-toolkit/issues/181)) ([075e730](https://github.com/DevSecNinja/ai-toolkit/commit/075e730f79b139296c37f0953a909ae3cfa9d485))
* **mise:** update tool dprint ( 0.54.0 ➔ 0.55.0 ) [automerge] ([#68](https://github.com/DevSecNinja/ai-toolkit/issues/68)) ([2b8601f](https://github.com/DevSecNinja/ai-toolkit/commit/2b8601f364926d20ec40d690527c7f3401c7556e))
* **mise:** update tool trivy ( 0.71.2 ➔ 0.72.0 ) [automerge] ([#74](https://github.com/DevSecNinja/ai-toolkit/issues/74)) ([1eaf9c8](https://github.com/DevSecNinja/ai-toolkit/commit/1eaf9c8ce2e48dcfb619a8742d93e67f2ef927fb))
* **mise:** update tool uv ( 0.11.32 ➔ 0.12.0 ) [automerge] ([#92](https://github.com/DevSecNinja/ai-toolkit/issues/92)) ([4422ac6](https://github.com/DevSecNinja/ai-toolkit/commit/4422ac632c084d3ab84dd4fa7cda998488b268cb))
* **mise:** update tool zizmor ( 1.25.2 ➔ 1.26.1 ) [automerge] ([#62](https://github.com/DevSecNinja/ai-toolkit/issues/62)) ([d355382](https://github.com/DevSecNinja/ai-toolkit/commit/d355382357606c41f36d65f96610067470d1e0c8))
* **mise:** update tool zizmor ( 1.26.1 ➔ 1.27.0 ) [automerge] ([#85](https://github.com/DevSecNinja/ai-toolkit/issues/85)) ([1fe40a6](https://github.com/DevSecNinja/ai-toolkit/commit/1fe40a602d92543124a364128688b2d6e9f5799f))
* **mise:** update tool zizmor ( 1.27.0 ➔ 1.28.0 ) [automerge] ([#88](https://github.com/DevSecNinja/ai-toolkit/issues/88)) ([b772d44](https://github.com/DevSecNinja/ai-toolkit/commit/b772d44a8aced244c63a4a40c27a5f4aa520ae8c))
* **mise:** update tool zizmor ( 1.28.0 ➔ 1.29.0 ) [automerge] ([#95](https://github.com/DevSecNinja/ai-toolkit/issues/95)) ([6d588cf](https://github.com/DevSecNinja/ai-toolkit/commit/6d588cf429122d5a42cf1cd100c6e1e578e0604b))
* **renovate:** recommend evidence-driven processing order ([#168](https://github.com/DevSecNinja/ai-toolkit/issues/168)) ([e508104](https://github.com/DevSecNinja/ai-toolkit/commit/e50810482dc4281a34c31f9437b2285ecda86f13))
* require an issue per PR and set a reviewable PR size ([#203](https://github.com/DevSecNinja/ai-toolkit/issues/203)) ([6fe721e](https://github.com/DevSecNinja/ai-toolkit/commit/6fe721e647c60deee90443cb20a1d35ce122c6be))
* **skills:** add confirmed Renovate triage and merge ([#163](https://github.com/DevSecNinja/ai-toolkit/issues/163)) ([6e40972](https://github.com/DevSecNinja/ai-toolkit/commit/6e409727840c8001c5c94e8a4df733b3e2b777a4))


### Bug Fixes

* **agents:** pin security analyzer to Sonnet 5 ([#135](https://github.com/DevSecNinja/ai-toolkit/issues/135)) ([3bf97f3](https://github.com/DevSecNinja/ai-toolkit/commit/3bf97f3d6f71dea72740d3ec1c04e7d020b928e4))
* **deps:** update dependency apm-cli ( 0.24.0 ➔ 0.24.1 ) [automerge] ([#67](https://github.com/DevSecNinja/ai-toolkit/issues/67)) ([686ac4f](https://github.com/DevSecNinja/ai-toolkit/commit/686ac4f0def1122b087a69933b158f6114687ed5))
* **generate-index:** parse block-scalar descriptions in frontmatter ([#60](https://github.com/DevSecNinja/ai-toolkit/issues/60)) ([a85b9bf](https://github.com/DevSecNinja/ai-toolkit/commit/a85b9bfb80b379226c1d0cc711cb40740df26f5e))
* **github-release:** update release jdx/mise ( v2026.6.11 ➔ v2026.6.14 ) [automerge] ([#64](https://github.com/DevSecNinja/ai-toolkit/issues/64)) ([470e76c](https://github.com/DevSecNinja/ai-toolkit/commit/470e76c9db808ba00bac0fe33d45e442a86183a7))
* **github-release:** update release jdx/mise ( v2026.7.0 ➔ v2026.7.5 ) [automerge] ([#77](https://github.com/DevSecNinja/ai-toolkit/issues/77)) ([8fde3e9](https://github.com/DevSecNinja/ai-toolkit/commit/8fde3e95c4f71cf10be0d63d514cb71a94681494))
* **github-release:** update release jdx/mise ( v2026.7.12 ➔ v2026.7.13 ) [automerge] ([#89](https://github.com/DevSecNinja/ai-toolkit/issues/89)) ([7ad0646](https://github.com/DevSecNinja/ai-toolkit/commit/7ad06461be2752ab6d21dc5800f37f346c7bfb59))
* **github-release:** update release jdx/mise ( v2026.7.13 ➔ v2026.7.14 ) [automerge] ([#90](https://github.com/DevSecNinja/ai-toolkit/issues/90)) ([d974d03](https://github.com/DevSecNinja/ai-toolkit/commit/d974d03c8497c57ca8ec754113131b2401542f6d))
* **github-release:** update release jdx/mise ( v2026.7.14 ➔ v2026.7.18 ) [automerge] ([#91](https://github.com/DevSecNinja/ai-toolkit/issues/91)) ([a3fd997](https://github.com/DevSecNinja/ai-toolkit/commit/a3fd997533426e26a5a2fc1b04b164a53294f0b0))
* **github-release:** update release jdx/mise ( v2026.7.5 ➔ v2026.7.7 ) [automerge] ([#82](https://github.com/DevSecNinja/ai-toolkit/issues/82)) ([c228f8d](https://github.com/DevSecNinja/ai-toolkit/commit/c228f8deeedb3f07a6839c4b4da73e53af4e3473))
* **github-release:** update release jdx/mise ( v2026.7.7 ➔ v2026.7.12 ) [automerge] ([#86](https://github.com/DevSecNinja/ai-toolkit/issues/86)) ([b5ecf14](https://github.com/DevSecNinja/ai-toolkit/commit/b5ecf140846e4146fabb074097a25ce9d42929dc))
* let release-please bump apm.yml version ([#205](https://github.com/DevSecNinja/ai-toolkit/issues/205)) ([4e1b096](https://github.com/DevSecNinja/ai-toolkit/commit/4e1b0968d5b86448b54c8e6308a794692594807d))
* **mise:** update tool dprint ( 0.55.0 ➔ 0.55.1 ) [automerge] ([#69](https://github.com/DevSecNinja/ai-toolkit/issues/69)) ([1d5caed](https://github.com/DevSecNinja/ai-toolkit/commit/1d5caed4d90d5e10972ab4cf21507cf0fb459dd0))
* **mise:** update tool dprint ( 0.55.1 ➔ 0.55.2 ) [automerge] ([#83](https://github.com/DevSecNinja/ai-toolkit/issues/83)) ([37da95f](https://github.com/DevSecNinja/ai-toolkit/commit/37da95f4145010dc6f33efa43ea1190b5fb6a479))
* **mise:** update tool lefthook ( 2.1.9 ➔ 2.1.10 ) [automerge] ([#78](https://github.com/DevSecNinja/ai-toolkit/issues/78)) ([e0d0184](https://github.com/DevSecNinja/ai-toolkit/commit/e0d0184f7141153920e6a3a315304da8db467be2))
* **mise:** update tool pipx:checkov ( 3.3.1 ➔ 3.3.2 ) [automerge] ([#65](https://github.com/DevSecNinja/ai-toolkit/issues/65)) ([9c45e17](https://github.com/DevSecNinja/ai-toolkit/commit/9c45e17453a71816d41314e59740e8b189fab790))
* **mise:** update tool pipx:checkov ( 3.3.2 ➔ 3.3.6 ) [automerge] ([#71](https://github.com/DevSecNinja/ai-toolkit/issues/71)) ([314fa7e](https://github.com/DevSecNinja/ai-toolkit/commit/314fa7ebce99e9759d094981411ab0499e056c9f))
* **mise:** update tool pipx:checkov ( 3.3.6 ➔ 3.3.8 ) [automerge] ([#79](https://github.com/DevSecNinja/ai-toolkit/issues/79)) ([626b870](https://github.com/DevSecNinja/ai-toolkit/commit/626b8707c6eba82ac390294831b228258c3179f8))
* **mise:** update tool pipx:checkov ( 3.3.8 ➔ 3.3.9 ) [automerge] ([#96](https://github.com/DevSecNinja/ai-toolkit/issues/96)) ([21fa45e](https://github.com/DevSecNinja/ai-toolkit/commit/21fa45ed71dca73a94dc41b2ecde84b4661ddf50))
* **mise:** update tool uv ( 0.11.25 ➔ 0.11.26 ) [automerge] ([#72](https://github.com/DevSecNinja/ai-toolkit/issues/72)) ([9d7f6a2](https://github.com/DevSecNinja/ai-toolkit/commit/9d7f6a2374cbff34e00b3c25b01f32be23ac5180))
* **mise:** update tool uv ( 0.11.26 ➔ 0.11.28 ) [automerge] ([#80](https://github.com/DevSecNinja/ai-toolkit/issues/80)) ([fa74a31](https://github.com/DevSecNinja/ai-toolkit/commit/fa74a313fcbc066b9f5180bd5eb479817e6d6c43))
* **mise:** update tool uv ( 0.11.28 ➔ 0.11.29 ) [automerge] ([#84](https://github.com/DevSecNinja/ai-toolkit/issues/84)) ([e428574](https://github.com/DevSecNinja/ai-toolkit/commit/e42857421074088f1beb1e32778c1de6bda0279b))
* **mise:** update tool uv ( 0.11.29 ➔ 0.11.32 ) [automerge] ([#87](https://github.com/DevSecNinja/ai-toolkit/issues/87)) ([d2ea866](https://github.com/DevSecNinja/ai-toolkit/commit/d2ea866ea2ddf4f9bad11d9a9dfbbe4dd55a2185))
* **mise:** update tool uv ( 0.12.0 ➔ 0.12.1 ) [automerge] ([#93](https://github.com/DevSecNinja/ai-toolkit/issues/93)) ([3b8bb4b](https://github.com/DevSecNinja/ai-toolkit/commit/3b8bb4bd086673b0bfa26cc9a6cafa2546a2cd02))
* **renovate:** address post-merge review findings from [#163](https://github.com/DevSecNinja/ai-toolkit/issues/163) ([#167](https://github.com/DevSecNinja/ai-toolkit/issues/167)) ([5cbc223](https://github.com/DevSecNinja/ai-toolkit/commit/5cbc22320cfd93cedc19698d26c2b7e4c74a5f2c))

## [0.8.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.7.0...v0.8.0) (2026-07-04)


### Features

* add writing-style instruction to curb AI tells ([#58](https://github.com/DevSecNinja/ai-toolkit/issues/58)) ([b9c618b](https://github.com/DevSecNinja/ai-toolkit/commit/b9c618b4e59c0dc2b9428a39c52a90cca1e83204))
* **deps:** update dependency apm-cli ( 0.22.0 ➔ 0.23.1 ) [automerge] ([#50](https://github.com/DevSecNinja/ai-toolkit/issues/50)) ([5af85d2](https://github.com/DevSecNinja/ai-toolkit/commit/5af85d2cbd64f1886592286f5660572eb9d58477))
* **mise:** update tool pipx:checkov ( 3.2.522 ➔ 3.3.1 ) [automerge] ([#51](https://github.com/DevSecNinja/ai-toolkit/issues/51)) ([70a2088](https://github.com/DevSecNinja/ai-toolkit/commit/70a208871e643e12835f830f94362591487e28a5))
* **mise:** update tool trivy ( 0.70.0 ➔ 0.71.2 ) [automerge] ([#52](https://github.com/DevSecNinja/ai-toolkit/issues/52)) ([1a21a58](https://github.com/DevSecNinja/ai-toolkit/commit/1a21a58418dc520f39963d2122df34725ef02167))

## [0.7.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.6.2...v0.7.0) (2026-07-01)


### Features

* add autofix workflow for automatic formatting ([2c52f57](https://github.com/DevSecNinja/ai-toolkit/commit/2c52f571ecbbff1c4e8aef88f4739da2e7575771))
* add lint workflow ([9a981c7](https://github.com/DevSecNinja/ai-toolkit/commit/9a981c7c705220b035210599d29e8c58bcfaf869))
* add tripit-exporter skill ([#47](https://github.com/DevSecNinja/ai-toolkit/issues/47)) ([1a1f583](https://github.com/DevSecNinja/ai-toolkit/commit/1a1f583fd650448536c5839ab71024354745f5e8))


### Bug Fixes

* fetch materialize branch before open-pr to resolve stale force-with-lease ([#43](https://github.com/DevSecNinja/ai-toolkit/issues/43)) ([b43082d](https://github.com/DevSecNinja/ai-toolkit/commit/b43082d32f27ff587a3f03ac93341768fa0df7ce))

## [0.6.2](https://github.com/DevSecNinja/ai-toolkit/compare/v0.6.1...v0.6.2) (2026-06-27)


### Bug Fixes

* disable all hooks in tool-guardian configuration ([cfc6918](https://github.com/DevSecNinja/ai-toolkit/commit/cfc6918c4a0eeec82ca904ef63ada402a2a8acaa))

## [0.6.1](https://github.com/DevSecNinja/ai-toolkit/compare/v0.6.0...v0.6.1) (2026-06-27)


### Bug Fixes

* disable all hooks in tool-guardian configuration ([e141858](https://github.com/DevSecNinja/ai-toolkit/commit/e141858e40be90dc68bcc7cc54e1ec6e8d6e0414))

## [0.6.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.5.0...v0.6.0) (2026-06-26)


### Features

* add Ada agent for personal knowledge vault management ([5e7af0e](https://github.com/DevSecNinja/ai-toolkit/commit/5e7af0e0736eef03bfd564f5c076772918eb9329))
* **deps:** update dependency apm-cli ( 0.21.0 ➔ 0.22.0 ) [automerge] ([#37](https://github.com/DevSecNinja/ai-toolkit/issues/37)) ([e6cf424](https://github.com/DevSecNinja/ai-toolkit/commit/e6cf4244c0a4a27a48a7f1616fbef5fe0c35ec30))
* **skills:** add obsidian skill (markdown + bases) with MIT attribution ([#38](https://github.com/DevSecNinja/ai-toolkit/issues/38)) ([8e9a47a](https://github.com/DevSecNinja/ai-toolkit/commit/8e9a47a7ac5adff3eed6d28cd7a81bc6950ad1ba))

## [0.5.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.4.0...v0.5.0) (2026-06-23)


### Features

* add new skills for personal assistant, commitment tracker, inbox triage, meeting transcript creation, and morning briefing ([fe3073e](https://github.com/DevSecNinja/ai-toolkit/commit/fe3073e31186cde8019cf67496984698a2f58aff))
* **deps:** curate awesome-copilot agents as pinned APM dependencies ([c1cec9f](https://github.com/DevSecNinja/ai-toolkit/commit/c1cec9f15cffb5cf8d89909b145ec05b5c443fd2))
* **deps:** self-consume curated agents and commit them as a review gate ([f8de0b1](https://github.com/DevSecNinja/ai-toolkit/commit/f8de0b1c0281227ef77747e77ad2d46852e19bd2))
* **hooks:** add tool-guardian native APM hook ([548b05d](https://github.com/DevSecNinja/ai-toolkit/commit/548b05db0902d626a9bfab89470a992924df67bb))


### Bug Fixes

* **ci:** pass GITHUB_TOKEN to apm install in materialize workflow ([5640f23](https://github.com/DevSecNinja/ai-toolkit/commit/5640f236cef0b58e1648e599af79af0bf3bb1137))
* **ci:** reconcile apm.lock.yaml on Linux in materialize ([d33ef57](https://github.com/DevSecNinja/ai-toolkit/commit/d33ef570b73a8e4ab51282e94197257bd99b8640))

## [0.4.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.3.0...v0.4.0) (2026-06-22)


### Features

* add FindMeetingTimes timezone handling skill to prevent misreading UTC slots ([4fe8365](https://github.com/DevSecNinja/ai-toolkit/commit/4fe836589b4f382bc48d031f3a57067b7e1ee033))
* add Focus Time Blocker skill to schedule deep-work time based on calendar gaps ([3b64fc7](https://github.com/DevSecNinja/ai-toolkit/commit/3b64fc7e6310e2f006dd4055fc034fd10c98d497))
* migrate git hooks from pre-commit to lefthook ([#19](https://github.com/DevSecNinja/ai-toolkit/issues/19)) ([ea7cae3](https://github.com/DevSecNinja/ai-toolkit/commit/ea7cae3e500bf098a84a01a1c606617493b7653e))

## [0.3.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.2.0...v0.3.0) (2026-06-21)


### Features

* add commit-and-release skill primitive ([#23](https://github.com/DevSecNinja/ai-toolkit/issues/23)) ([e009983](https://github.com/DevSecNinja/ai-toolkit/commit/e00998393f240de1cbaf1ec7a054f294a4365263))
* declare GitHub and Microsoft Learn MCP servers ([#24](https://github.com/DevSecNinja/ai-toolkit/issues/24)) ([19fd62b](https://github.com/DevSecNinja/ai-toolkit/commit/19fd62beaf1ea1f429e8a6c16b099c6e33163cba))
* migrate Dutch Real Estate Agent into .apm/ as an agent primitive ([#25](https://github.com/DevSecNinja/ai-toolkit/issues/25)) ([c662d36](https://github.com/DevSecNinja/ai-toolkit/commit/c662d36fcda29b24ba5b1472117b4f3a0e46769e))

## [0.2.0](https://github.com/DevSecNinja/ai-toolkit/compare/v0.1.1...v0.2.0) (2026-06-21)


### Features

* Add org conventions as an APM instruction primitive ([#21](https://github.com/DevSecNinja/ai-toolkit/issues/21)) ([8110bb0](https://github.com/DevSecNinja/ai-toolkit/commit/8110bb097066eae06c96728a1673b8b990f97a52))

## [0.1.1](https://github.com/DevSecNinja/ai-toolkit/compare/v0.1.0...v0.1.1) (2026-06-21)


### Bug Fixes

* delete clawpilot/automations/.gitkeep ([d42fa97](https://github.com/DevSecNinja/ai-toolkit/commit/d42fa97468bf8109971ec7328578fdb2bdd14a2a))

## 0.1.0 (2026-06-21)


### Features

* add Dutch Real Estate Agent agent with comprehensive guidance and core behaviors ([419f0ee](https://github.com/DevSecNinja/ai-toolkit/commit/419f0ee641f0313cc5517501abb4cce77ef44751))
* Add Home Assistant Notification Optimizer prompt for concise notifications ([d93dfd1](https://github.com/DevSecNinja/ai-toolkit/commit/d93dfd10bd540d0a3a8419f3a55d7173899c5fad))
* add Outlook inbox triage documentation with AI model info ([d639446](https://github.com/DevSecNinja/ai-toolkit/commit/d639446ac8776579355f52d0ffd42841c2f79932))
* Add prompt for generating informal messages ([9646f62](https://github.com/DevSecNinja/ai-toolkit/commit/9646f626a2d98e86e0bdc06f961bd581b5f1e2cc))
* create focus-time-blocker.md for calendar management ([2e7d0fb](https://github.com/DevSecNinja/ai-toolkit/commit/2e7d0fbad0577c9d2d2f12a5f79e9ac34527fe85))
* remove markdown link check from validation workflow ([29c8e67](https://github.com/DevSecNinja/ai-toolkit/commit/29c8e67cfbce0cd0a84d227b8e8136195defde84))


### Bug Fixes

* enable globstar/nullglob and improve FILE_VALID logic in validation script ([f70c225](https://github.com/DevSecNinja/ai-toolkit/commit/f70c2256bad899fd3bceeb63f38feab690b88841))
* Update markdown validation workflow to specify paths for push and pull request events ([65b0740](https://github.com/DevSecNinja/ai-toolkit/commit/65b07407f1f872941a12ae9a916f1a3178a05df9))


### Miscellaneous Chores

* cut first release as 0.1.0 ([849f021](https://github.com/DevSecNinja/ai-toolkit/commit/849f0219b7b281a70e77a557952cb5cc45cad947))
