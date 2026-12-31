# Connect through Omni MCP or the Omni CLI

For migration work follow [migration routing](migration-routing.md). With a saved engagement supply `--project DIR --purpose model_read --provider omni` plus the actual `--omni-mcp-tool` or `--operation` for the connection. Use the exact purpose for each subsequent operation. Reserve BI Importer operations for the [explicit handoff](bi-import-handoff.md). Discovery and route checks confer no authority to read or write.

Honor a user-selected connection, including on resume. Otherwise [offer both methods](start-omni.md#choose-an-omni-connection) and offline planning in chat, even when one method is already present.

1. Check the host’s Omni MCP registry for the next operation and inspect local CLI availability without executing a candidate. A Topic listing cannot establish App creation access. Documentation search and the local workflow MCP server do not establish an Omni data connection. Report inaccessible inventories as unknown.
2. If the user chooses MCP, match the operation to the configured Omni tool. For CLI, check support for the task and any existing installation before [offering installation](#check-before-offering-cli-installation). Retain declined offers. A chat without local execution can arrange operator help or plan offline.
3. For migrations, [confirm the intended source and Omni accounts](start-omni.md) and read scope. Carry the chosen tool into the host inventory. If it cannot do the task, explain what is missing and let the user choose an alternative.

Discovery identifies a candidate connection. Verify the intended identity, instance, Topic access and any DMA handoff through the existing Stage A workflow. Use the existing publication and access approvals for writes. If the operation or target changes, check coverage again.

## Agent and host diagnostics

Keep decisions and recovery in chat. Never ask the user to run these checks, set variables or type a key into a prompt. For a migration, check each operation first. Honor the selected method. A Windows CLI candidate needs a qualified runner for the requested operation before asking for read consent. Offer [private API setup](api-setup.md) only when a supported adapter covers the gap.

The host owns MCP discovery. Pass the exact matching identifier from the configured Omni connector. When the host completed discovery and found no matching operation, use the second invocation instead. Omitting both discovery flags leaves MCP availability unknown.

```sh
OAA_SETUP=skills/omni-artifact-accelerator/scripts/omni_cli_setup.py
python3 -I -S -B "$OAA_SETUP" --omni-mcp-tool "$OAA_MATCHING_TOOL"
python3 -I -S -B "$OAA_SETUP" --no-matching-omni-mcp-tool
```

| Automatic or MCP result | Agent action |
| --- | --- |
| `use_mcp` | Continue through the named tool and the normal access checks. Skip CLI setup. |
| `inspect_host_mcp` | Inspect the host’s available Omni tools. If discovery is unavailable, explain the limitation and available alternatives. |
| `choose_connection` | Show both options and any `cli_guidance` without selecting one. Keep an existing choice unless the user changes it. |
| `mcp_operation_unavailable` | The explicitly selected MCP route lacks this operation. Surface that gap and available alternatives. |
| `inspect_configured_cli`, `inspect_existing_cli` | Verify the CLI candidate as described below before use. |

Use `--route mcp` with the observed tool for an explicit MCP choice or `--route cli` without an MCP tool for CLI setup. An explicit API or offline route skips both connection checks. Hosts without a shell can use an explicitly selected MCP directly. Retain the existing execution requirements for later gates.

## Preview a Windows CLI version check

Native Windows x64 setup reports `version_check: host_preview_only`. After confirming the official origin of an existing `omni.exe`, have the host supply its absolute path as `OAA_OMNI_CLI_PATH` and its independently verified **installed binary** digest as `OAA_OMNI_CLI_SHA256`. Use a direct executable on a local fixed NTFS volume. The file reader rejects reparse points and files with multiple hard links. The operator host can preview the check from the checkout.

```powershell
py -3 -I -S -B skills/omni-artifact-accelerator/scripts/omni_cli_setup.py --route cli --preview-windows-version
```

The preview reads the file, checks the pin and x64 PE header, and returns `executed: false` with an argument list for the host. A separately authorized host can run that exact `--version` check after protecting the pinned path through launch. Use an empty private profile and temporary directory, omit credentials, disable the update notifier, cap each output stream at 4 KiB, and terminate the process tree if the ten-second deadline or a byte limit is reached. Only the host's observed output establishes the installed version.

The packaged POSIX CLI runner remains disabled on Windows. For CLI delivery use the qualified operator host and its operation-specific permission checks. For an existing approved binary, the host can call `check_windows_version(setup, private_parent, host)` after reviewing the preview. Its `authorize_version_check` callback must approve the exact invocation. The local executor checks the image again, uses a bounded job and empty private profile, and returns only the parsed version and digest.

On Windows 11, the user can choose [local API draft verification](start-omni.md#check-a-windows-draft-before-building) for an existing document or [separate publication](start-omni.md#check-windows-app-publication) for an existing App's reviewed main draft. Each requires an approved private Omni user profile and its own Windows Hello confirmation without a CLI or separate service. Ask before changing the selected connection.

When installation is separately approved, provide the original plan digest, verified x64 ZIP and private NTFS directory to `stage_archive`. This only stages `omni.payload` and verifies its bytes. The host handles activation and any subsequent check separately. Inspect unexpected files left in the private directory before retrying.

## Check before offering CLI installation

Once the user chooses the CLI, use the selected orchestrator's own helper on the intended machine:

```sh
OAA_SETUP=skills/omni-artifact-accelerator/scripts/omni_cli_setup.py
python3 -I -S -B "$OAA_SETUP" --route cli
```

| Result | Agent action |
| --- | --- |
| `inspect_configured_cli`, `inspect_incomplete_pin` | Check the existing host configuration. A missing file, mismatched digest or incomplete pin needs reconciliation with its owner. |
| `inspect_existing_cli` | Confirm this is the official, approved executable. Resolve any package-manager link to its canonical binary. Reuse it if covered. Finding a name on PATH neither establishes provenance nor authorizes execution. |
| `check_windows_cli_support` | Check for a qualified Windows runner for this exact operation before offering installation. If supported, continue with the same release review below. Otherwise keep the selected method pending, explain the limitation and offer supported alternatives or local planning. |
| `prepare_install_offer` | Read public metadata from the returned official release API with the host's approved read tool. Save that JSON in a private temporary location. Prepare the offer below. No binary is needed yet. |
| `unsupported_platform`, `inspect_destination` | Explain the specific gap and offer an available connector or operator-managed installation. |

```sh
python3 -I -S -B "$OAA_SETUP" --route cli --release-metadata "$OAA_RELEASE_JSON"
```

The planner selects one stable tagged asset for the current OS and architecture, verifies its official URL and requires a published SHA-256 digest. A missing digest, unmatched platform or unavailable metadata leaves installation pending. The read-only plan can be prepared offline from official release metadata the operator has already obtained. [Official installation guide and supported platforms](https://github.com/exploreomni/cli#installation)

## Ask once for the exact installation

Use a short question with real values from the plan:

> I can install Omni CLI {version} for your account at {destination} and run a local version check. May I proceed? You can also skip setup or use your existing Omni connection.

Show the platform, official archive link, SHA-256 and actions in the review details. Cover the tagged release's bundled dependencies, license, provenance, known advisory information and verification limits under the [dependency policy](dependency-policy.md). The scope is one prebuilt binary, temporary files, the necessary user-owned directory and a local version check. The only download is from the official release and its GitHub asset delivery service. Describe removal of this exact new file as rollback. Use the host's real one-time approval interface when available. The user must consent, and Austin's project dependency sign-off must cover these exact actions. When the user is the authorized approver, one scoped approval can cover both.

A qualified host executes the approved steps on the user's behalf. A chat response, an agent-written file or the plan hash alone cannot authenticate host authority. If declined, retain that choice. If the host cannot enforce the grant or reach the **intended machine**, provide the exact plan for the operator and continue independent work. Never silently install, upgrade the existing CLI, run an installer from a moving branch, or request a permanent shell permission.

## Complete the approved install

1. Have the trusted host bind the exact plan and dependency review to the permission. Create a private temporary directory on the destination filesystem. Check that the destination directory belongs to the user, that other users cannot write to it, and that its path has no links or redirections. Create it with private permissions if necessary. Use the current user's access.
2. Download the plan's exact `url` into that staging directory through the approved host transport. Use HTTPS, bounded downloads and GitHub's official asset-delivery origins. Omit credentials. Retain the reviewed metadata. Use an already-approved attestation verifier if required by the organization. [Upstream verification](https://github.com/exploreomni/cli#verifying-release-artifacts)
3. Run the following with the `plan_sha256` from the host approval. The helper rechecks the offer and archive digest, reads only the named binary, and creates a new, non-executable `omni.payload` in the private directory. It returns the **binary** digest used by the transport. A changed offer or failed checksum stops the install.

```sh
python3 -I -S -B "$OAA_SETUP" --route cli --release-metadata "$OAA_RELEASE_JSON" \
  --plan-sha256 "$OAA_PLAN_SHA256" --archive "$OAA_ARCHIVE" --stage-in "$OAA_STAGE"
```

4. Have the host perform the following file operation under the actual install grant. Supply `staged` from its private staging directory, `destination` from the approved plan and `binary_sha256` from step 3. The new hard link fails if the destination appeared concurrently. On interruption, inspect the destination and its digest before retrying. Remove only this run's temporary files.

```python
# Trusted host operation, after checking the user-owned directory and approval.
from pathlib import Path
import hashlib
import os

staged, destination = Path(staged), Path(destination)
if staged.resolve(strict=True) != staged or destination.parent.resolve(strict=True) != destination.parent:
    raise ValueError("The approved paths must be canonical")
if hashlib.sha256(staged.read_bytes()).hexdigest() != binary_sha256:
    raise ValueError("Staged bytes changed")
if os.name == "posix":
    staged.chmod(0o700)
os.link(staged, destination)
if hashlib.sha256(destination.read_bytes()).hexdigest() != binary_sha256:
    raise ValueError("Installed bytes need investigation")
```
5. Run the **absolute, verified executable** with `--version` using the host's clean environment without credentials, with `OMNI_NO_UPDATE_NOTIFIER=1`. Compare the reported version with the selected tag. Report the installed path and version, or the precise verification failure. Using the absolute path also works when the user's bin directory is off PATH.
6. For the accelerator's bounded POSIX transport, supply the canonical executable path as `OAA_OMNI_CLI_PATH` and its **installed binary** SHA-256 as `OAA_OMNI_CLI_SHA256` through the approved host configuration. This native binary runs directly. Use a clean host configuration with `OAA_OMNI_RUNTIME_PATH` and `OAA_OMNI_RUNTIME_SHA256` absent. An existing interpreter configuration needs owner review before switching. The official Windows binary supports direct CLI use. For accelerator operations through the Windows CLI, use the managed path above. The local API draft path does not run this binary.

**Connecting Omni comes next.** Verify the intended instance and identity separately at Stage A. For bounded adapters, use the host's approved secret mechanism or a supported private profile after opt-in. A successful version check establishes local execution only. Leave shell profiles, saved credentials and tenant resources under their own permissions. [Official CLI quick start](https://github.com/exploreomni/cli#quick-start)

## Review before acquisition or execution

Use [dependency vetting](dependency-vetting.md) for the specific platform release, executable and bundled libraries. Discovery and archive inspection supply no install or execution permission. The Windows version check requires a current operator review of the measured preview with action `verify_omni_cli_version`. The host must separately confirm human approval for that exact preview and review digest. Hold if either is unavailable.
