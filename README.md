# Omni Artifact Accelerator

Create dashboards, workbooks and Apps in Omni or migrate existing reports. You can also prepare paginated documents with native Reports Beta. Pair with the [Data Model Accelerator](https://github.com/exploreomni/Data-Model-Accelerator) to review the definitions behind them.

[Illustrated tour](docs/guided-tour.md) · [Start a project](#quick-start) · [Resume work](#resume-work) · [Documentation](#documentation)

> **First visit?** Try the tour with fictional sales data. It works with either accelerator folder and needs no sign-in to Omni or a data source.

1. **Get the folder.** Use your existing copy or choose **Code → Download ZIP** on GitHub and extract it.
2. **Open the folder** containing `AGENTS.md` and `skills` in Claude Code, Codex or Cursor. In Claude Desktop, choose the **Code** tab.
3. **Send “Show me around”** in chat. Look for **Sample** and **Weekly Sales**. You can go back, start over or stop at any time.

[See where to click on Mac and Windows](docs/guided-tour.md) · [Explore six short lessons](docs/training/README.md)

## Quick start

**1. Open your workspace.** For a migration or refactor, put both accelerators side by side in a private local folder and open either one. For a new artifact on an existing model, this folder is enough. Keep project files outside the accelerator folders.

<details>
<summary>Get both accelerators in one chat message</summary>

Open an empty private folder in an assistant with Git access and send this message.

> Clone `https://github.com/exploreomni/Omni-Artifact-Accelerator.git` and `https://github.com/exploreomni/Data-Model-Accelerator.git` side by side here. Leave existing copies alone. Read `AGENTS.md` in either accelerator folder and follow the shared guide once. Start Omni.

If you already have both folders open in one workspace, just say **Read AGENTS.md inside either accelerator folder and follow its Start Omni guide.**

</details>

**2. Describe your goal.** Say **Start Omni** for the menu or use your own words. The assistant asks about missing details. Sample choices stay in the tour.

| Goal | Try saying |
| --- | --- |
| Move a report | “Move my monthly sales report to Omni. Keep the date filters and check the totals.” |
| Improve existing work | “Two reports disagree about returns. Help me find out why.” |
| Build something new | “Help store managers see why net sales fell this week.” |
| Explore options | “I’m not sure what I need yet. Help me decide.” |

**3. Choose how to connect.** When you need live data, choose **Omni MCP** in your assistant, **Set up Omni CLI** on your computer, or **Plan without connecting**. Finding a connector doesn’t select it. The assistant checks for an existing CLI and asks before downloading or installing anything. Confirm the account and what the assistant can read separately. [Compare connection options](skills/omni-artifact-accelerator/references/start-omni.md#choose-an-omni-connection)

If you opt into [private API setup](skills/omni-artifact-accelerator/references/api-setup.md) on a supported computer, the assistant opens a private `.env` file in TextEdit or Notepad. Enter credentials there, save and reply **Saved**. Keep keys and passwords out of chat.

**Migrating reports?** A read-only browser comparison and a prefilled Excel tracker are optional. Use the yellow cells for your priorities and context. An editable Omni workbook holds the analysis itself. The assistant confirms your destination before building. BI Importer requires an explicit request and separate approval.

## Resume work

| Where you left off | What to do |
| --- | --- |
| Still answering questions | Say **Save this as Monday Counts**. Later, return to the same workspace and say **Resume Monday Counts**. You can correct the recap in chat. |
| Setup paused a new build | Stay in the same chat. If you approve a clean copy, the assistant keeps the brief and pending question. It verifies the copy and checks access again before any live lookup. [How recovery works](skills/omni-artifact-accelerator/references/start-omni.md#continue-a-new-build) |
| Work already underway | Reopen the original workspace with the same accelerator versions. Ask to continue the project by name. The assistant checks [saved decisions](skills/omni-artifact-accelerator/references/interview-decisions.md) before asking about missing details. |

**On Windows**, choose a short private folder outside synced storage and app data. If extraction fails, keep the original and [try a shorter folder](docs/guided-tour.md#1-find-the-folder). With a complete copy open, you can say **Check a shorter private folder**.

## Choose a workflow

| What people need | Where to start |
| --- | --- |
| Explore a question and edit the analysis | [Workbook and migration choices](skills/omni-artifact-accelerator/references/migration-routing.md) |
| Monitor measures, filter and drill into details | [Native dashboard](docs/HOW_TO.md#new-dashboard-or-app) |
| Investigate an issue across several steps | [Omni App](skills/omni-artifact-accelerator/references/data-first-product-workflow.md) |
| Prepare a paginated document for print or export | [Native Reports Beta](docs/HOW_TO.md#native-reports-beta) |
| Move an existing experience | [Source guides and limits](docs/parser-coverage.md#choose-a-source) · [Migration walkthrough](docs/HOW_TO.md#migrate-an-existing-experience) |
| Use an existing Topic or resolve a missing metric | [Topic review](skills/omni-artifact-accelerator/references/standalone-modeling.md) · [Model handoff](docs/HOW_TO.md#work-with-data-model-accelerator) |

## What to expect

For a new build, start with the decision someone needs to make. For example, a store manager might need to tell a change in sales volume from a change in returns. You can explore ideas before choosing a format.

1. **Check the data.** Confirm access, metric definitions and a result you can verify independently.
2. **Choose the experience.** For a faithful migration, review one specification against the source. For a redesign or new dashboard or App, compare three concepts and select a direction. [See the workflow](docs/training/README.md#see-the-agent-flow).
3. **Review the result.** Test filters, totals, interactions and access for the intended audience. Keep unresolved differences visible. [Review and delivery checklist](docs/training/05-review.md).

**Publishing needs separate approval.** Creating a new App document publishes its initial version immediately. Review the exact candidate and destination first. [Native delivery routes](docs/HOW_TO.md#from-a-local-candidate-to-native-delivery)

## Documentation

| I need to | Start here |
| --- | --- |
| Set up or reconnect | [Mac setup](#mac-setup) · [Windows setup (preview)](docs/windows-setup.md) · [Shared guide](skills/omni-artifact-accelerator/references/start-omni.md) |
| Start or continue a project | [How-to guide](docs/HOW_TO.md) · [Resume on the original version](docs/HOW_TO.md#resume-a-project-on-its-original-version) |
| Plan a migration | [Source catalog](skills/omni-artifact-accelerator/references/source-catalog.md) · [Source evidence](docs/parser-coverage.md) · [Batches and sign-off](skills/omni-artifact-accelerator/references/migration-batches.md) |
| Refine the design | [Brand and assets](docs/HOW_TO.md#brand-and-reusable-assets) · [Design example](docs/design-context-and-decisions.md) · [Specialist roles](docs/training/01-understand.md#meet-the-responsibilities) |
| Review or maintain the package | [App release checks](skills/omni-artifact-accelerator/references/app-release.md) · [Security](docs/SECURITY.md) · [Testing](docs/TESTING.md) · [Windows checks](docs/windows-parity-tests.md) |

### Mac setup

Use the [illustrated guide](docs/guided-tour.md#2-open-the-folder-in-one-desktop-app) to open the workspace in a local assistant. For a new project, allow access to a private folder beside the checkouts. If the assistant cannot see the repository, point it to `Omni-Artifact-Accelerator/AGENTS.md` inside the workspace. [Host configuration](docs/HOW_TO.md#host-configuration-and-troubleshooting)

<details>
<summary>Optional Git setup for Mac and Linux</summary>

For a fresh installation, use an empty workspace. For saved work, reopen the original workspace and release instead.

```sh
mkdir -p ~/omni-workspace
cd ~/omni-workspace
git clone https://github.com/exploreomni/Omni-Artifact-Accelerator.git
git clone https://github.com/exploreomni/Data-Model-Accelerator.git
```

Open `omni-workspace` and say **Read Omni-Artifact-Accelerator/AGENTS.md and Start Omni.**

</details>

## Licensing

Customers can run and modify the accelerator internally. Partners can charge for migration services and deliver the resulting dashboards, Apps, reports and models. Free forks are permitted with attribution and a description of changes. Selling a copy or rebranded fork, commercially sublicensing the accelerator, or charging for hosted access requires a separate written agreement. Contact the repository maintainers for commercial licensing. [License](LICENSE) · [Attribution and third-party notices](NOTICE.md)

When sharing a standalone skill, include the license and notices with the copy. Keep the original DMA MIT notice with the adapted Topic modeling guidance. [Modeler provenance](skills/omni-bi-engineer/references/semantic-modeler/PROVENANCE.md)
