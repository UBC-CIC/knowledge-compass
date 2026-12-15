# Deployment Guide

## Table of Contents

- [Deployment Guide](#deployment-guide)
  - [Table of Contents](#table-of-contents)
  - [Requirements](#requirements)
    - [Configure AWS CLI Access with SSO](#configure-aws-cli-access-with-sso)
    - [Request Higher Bedrock LLM Invocation Quotas](#request-higher-bedrock-llm-invocation-quotas)
  - [Deployment](#deployment)
    - [Step 1: Fork \& Clone The Repository](#step-1-fork--clone-the-repository)
    - [Step 2: Upload Secrets \& Parameters](#step-2-upload-secrets--parameters)
    - [Step 3: CDK Deployment](#step-3-cdk-deployment)
      - [Initialize the CDK stack](#initialize-the-cdk-stack)
      - [Deploy the stacks](#deploy-the-stacks)
      - [Optional context flags](#optional-context-flags)
      - [Admin emails and the Cognito daily email limit](#admin-emails-and-the-cognito-daily-email-limit)
      - [Stacks Deployed](#stacks-deployed)
    - [Step 4: Authorize the GitHub Connection and Build the Images](#step-4-authorize-the-github-connection-and-build-the-images)
  - [Post-Deployment](#post-deployment)
    - [Step 1: Check the Frontend Deployment](#step-1-check-the-frontend-deployment)
    - [Step 2: Configure Admin User](#step-2-configure-admin-user)
    - [Step 3: Visit Web App](#step-3-visit-web-app)
    - [Step 4: Add Content](#step-4-add-content)
    - [Step 5: Run the Smoke Tests](#step-5-run-the-smoke-tests)
    - [CORS and Allowed Origins](#cors-and-allowed-origins)
      - [Adding Custom Allowed Origins](#adding-custom-allowed-origins)
  - [Troubleshooting](#troubleshooting)
  - [Cleanup](#cleanup)
    - [Taking down the deployed stack](#taking-down-the-deployed-stack)

## Requirements

Accounts: [AWS](https://aws.amazon.com/account/) and [GitHub](https://github.com/).

Tools:

- [git](https://git-scm.com/downloads)
- [AWS CLI](https://aws.amazon.com/cli/) v2
- [Node.js](https://nodejs.org/en/download) 24 LTS with npm 10+
- [Python](https://www.python.org/downloads/) 3.15
- AWS CDK CLI: installed by `npm ci` in `cdk/`; run it as `npx cdk`

### Configure AWS CLI Access with SSO

Every AWS command in this guide runs with an AWS CLI profile (`--profile <YOUR-PROFILE-NAME>`). If your organization signs in to AWS through IAM Identity Center (SSO), create that profile once with `aws configure sso`. SSO gives the CLI short-lived credentials, so no long-lived access keys are stored on your computer.

Before you start, collect these from your AWS access portal or your AWS administrator:

- The **SSO start URL**, for example `https://<your-portal>.awsapps.com/start`.
- The **SSO Region**: the Region where your organization runs IAM Identity Center. It can differ from the Region you deploy to.
- The **account** you are deploying into, and a **role** (permission set) that can bootstrap and deploy CDK apps. CDK creates IAM roles, so a read-only or developer role that cannot create IAM roles is not enough. In a development account this is usually `AdministratorAccess`.

Run the wizard:

```bash
aws configure sso
```

It asks these questions:

| Prompt | What to enter |
|---|---|
| SSO session name | Any short name, for example `example` |
| SSO start URL | Your start URL |
| SSO region | Your SSO Region |
| SSO registration scopes | Press Enter to accept `sso:account:access` |

A browser window opens. Sign in and allow the request. The CLI then lists the accounts and roles you can use; choose the deployment account and role. It then asks:

| Prompt | What to enter |
|---|---|
| Default client Region | The Region you deploy to, for example `ca-central-1`. CDK deploys the stacks to this profile's Region |
| CLI default output format | `json` |
| Profile name | The name you will pass as `--profile`, for example `kc-dev` |

Check that the profile works. The command prints the account ID and the role you chose:

```bash
aws sts get-caller-identity --profile <YOUR-PROFILE-NAME>
```

SSO sessions expire. The AWS access portal default is 8 hours, and your administrator can change it. When a command fails with `Token has expired and refresh failed`, sign in again:

```bash
aws sso login --profile <YOUR-PROFILE-NAME>
```

Sign in again just before `cdk deploy --all`, so the session does not expire partway through a long deploy.

### Request Higher Bedrock LLM Invocation Quotas

Before launch, check the Bedrock "requests per minute" and "tokens per minute" quotas in the Service Quotas console for Claude Haiku 5.5 (`us.anthropic.claude-haiku-5-5`) and embedding model (Amazon Titan Text Embeddings V2). Request increases to match your expected traffic; approval can take 1–2 days. See [Bedrock service quotas](https://docs.aws.amazon.com/general/latest/gr/bedrock.html#limits_bedrock).

## Deployment

Both pipelines read the repository through one AWS CodeConnections connection that you authorize in [Step 4](#step-4-authorize-the-github-connection-and-build-the-images). If the repository belongs to a GitHub organization, line up an organization owner or repository admin for that step before you deploy (see **Who** in Step 4).

### Step 1: Fork & Clone The Repository

Fork this repository on GitHub (**Fork**, then **Create fork**), then clone your fork and install dependencies:

```bash
git clone https://github.com/<YOUR-GITHUB-USERNAME>/knowledge-compass.git
cd knowledge-compass/cdk && npm ci
cd ../frontend && npm ci
```

### Step 2: Upload Secrets & Parameters

Commands in this guide use bash. On Windows, use Git Bash or WSL. In PowerShell, replace the line-continuation `\` with a backtick and escape the inner JSON double quotes as `\"` (see the example after the database secret).

Replace `<YOUR-PROFILE-NAME>` with your AWS CLI profile in every command (see [Configure AWS CLI Access with SSO](#configure-aws-cli-access-with-sso)).

GitHub username (the owner of your fork):

```bash
aws ssm put-parameter \
  --name "KC-owner-name" \
  --value "<YOUR-GITHUB-USERNAME>" \
  --type String \
  --profile <YOUR-PROFILE-NAME>
```

Database username of your choice (for example `KCDatabaseUser`):

```bash
aws secretsmanager create-secret \
  --name KCSecrets \
  --secret-string '{"DB_Username":"<YOUR-DB-USERNAME>"}' \
  --profile <YOUR-PROFILE-NAME>
```

<details>
<summary>PowerShell version of the database secret</summary>

```powershell
aws secretsmanager create-secret `
  --name KCSecrets `
  --secret-string '{\"DB_Username\": \"<YOUR-DB-USERNAME>\"}' `
  --profile <YOUR-PROFILE-NAME>
```

</details>

Allowed email domains for **administrator** accounts, as a comma-separated list with no spaces, in lowercase (for example `example.ca,example.org`). Domains must match exactly; subdomains are not included. The Cognito pre-sign-up trigger rejects an account with any other domain, including one you create in the Cognito console. Public users have no account, so this list does not affect them.

```bash
aws ssm put-parameter \
    --name "/KC/AllowedEmailDomains" \
    --value "example.ca" \
    --type SecureString \
    --profile <YOUR-PROFILE-NAME>
```

<details>
<summary>PowerShell version of the GitHub username and allowed email domains</summary>

```powershell
aws ssm put-parameter `
    --name "KC-owner-name" `
    --value "<YOUR-GITHUB-USERNAME>" `
    --type String `
    --profile <YOUR-PROFILE-NAME>

aws ssm put-parameter `
    --name "/KC/AllowedEmailDomains" `
    --value "example.ca" `
    --type SecureString `
    --profile <YOUR-PROFILE-NAME>
```

</details>

The application uses Claude Haiku 5.5 for all text generation (router, detective, partial and suggestion replies, grounding check, titles, guideline labelling). It reads the model ID from the SSM parameter `/KC/LLM/HaikuArn`. You must create it before deploying.

```bash
aws ssm put-parameter \
    --name "/KC/LLM/HaikuArn" \
    --value "us.anthropic.claude-haiku-5-5" \
    --type String \
    --profile <YOUR-PROFILE-NAME>
```

<details>
<summary>PowerShell version of the model parameter</summary>

```powershell
aws ssm put-parameter `
    --name "/KC/LLM/HaikuArn" `
    --value "us.anthropic.claude-haiku-5-5" `
    --type String `
    --profile <YOUR-PROFILE-NAME>
```

</details>

### Step 3: CDK Deployment

The CDK deployment also creates the Bedrock guardrail; see [`BEDROCK_GUARDRAILS.md`](./BEDROCK_GUARDRAILS.md) to customize it.

The deployment creates a new VPC. To deploy into a VPC you already have, see [Deploying into an Existing VPC](./MODIFICATION_GUIDE.md#deploying-into-an-existing-vpc) before continuing.

Run the commands below from the `cdk/` directory.

#### Initialize the CDK stack

Bootstrap once per account and Region (skip if CDK has already been bootstrapped there):

```bash
npx cdk bootstrap aws://<YOUR_AWS_ACCOUNT_ID>/<YOUR_ACCOUNT_REGION> --profile <YOUR-PROFILE-NAME>
```

The bootstrap command is the same in PowerShell.

#### Deploy the stacks

This is the complete command for a standard deployment. It needs no optional flags.

```bash
npx cdk deploy --all \
  --context StackPrefix=<YOUR-STACK-PREFIX> \
  --context environment=dev \
  --context versionNumber=1.0.0 \
  --context githubRepo=knowledge-compass \
  --profile <YOUR-PROFILE-NAME>
```

<details>
<summary>PowerShell version of the deploy</summary>

```powershell
npx cdk deploy --all `
  --context StackPrefix=<YOUR-STACK-PREFIX> `
  --context environment=dev `
  --context versionNumber=1.0.0 `
  --context githubRepo=knowledge-compass `
  --profile <YOUR-PROFILE-NAME>
```

</details>

| Value | Required? | What it does |
|---|---|---|
| `StackPrefix` | Required | Prefixed onto the stack names and the physical names of their resources, for example `KC`. Choose one that no other deployment in the account uses |
| `githubRepo` | Required | Your fork's repository name (`knowledge-compass` unless you renamed it). The owner comes from `KC-owner-name` ([Step 2](#step-2-upload-secrets--parameters)) |
| `environment` | Optional, defaults to `dev` | `dev`, `test` or `prod`. Sets the `Environment` tag and the CICD environment name |
| `versionNumber` | Optional | Informational only; no stack uses it |

Deployment takes 15–30 minutes. You will be asked to approve IAM and security group changes. During the deploy, complete [Step 4](#step-4-authorize-the-github-connection-and-build-the-images) as soon as the CICD stack finishes.

#### Optional context flags

**Every flag in this section is optional.** The command in [Deploy the stacks](#deploy-the-stacks) works without any of them. Add a flag only when you need what it does, as one more `--context <flag>=<value>` line in the deploy command.

For a shared or production environment, we recommend `alarmEmail` and `lifecycleAlertEmail`. Without them, alarms and model lifecycle alerts still fire, but nobody is emailed.

CDK does not remember these values between deploys. Pass the same flags on every later `cdk deploy`; a deploy that leaves a flag out undoes what it set, for example by removing the alarm email subscription.

**Notifications**

| Flag | Example value | What it does |
|---|---|---|
| `alarmEmail` | `ops@example.org` | Emails operational alarms (errors, throttling, WAF blocks, failed library searches) to this address. AWS first sends a confirmation email; select the link in it to start receiving alarms |
| `lifecycleAlertEmail` | `ops@example.org` | Emails model lifecycle alerts, for example when a Bedrock model the app uses is marked for retirement or an embedding space check fails. Confirm the subscription email the same way |
| `lifecycleAlertEmailParam` | `/KC/LifecycleAlertEmail` | Same as `lifecycleAlertEmail`, but reads the address from an SSM String parameter you create, which keeps the address out of the command line. Ignored when `lifecycleAlertEmail` is set |

**Cost**

| Flag | Example value | What it does |
|---|---|---|
| `monthlyBudgetUsd` | `200` | Creates a monthly AWS Budget in `<PREFIX>-Cost` with alerts at 50, 80 and 100 % of the amount, sent to the alarm topic (so set `alarmEmail` too). The budget covers the whole account, not only this app |

**Admin email**

| Flag | Example value | What it does |
|---|---|---|
| `cognitoSesFromEmail` | `no-reply@example.org` | Sends admin emails from your own Amazon SES address instead of Cognito's built-in sender, which allows only 50 emails a day. See [Admin emails and the Cognito daily email limit](#admin-emails-and-the-cognito-daily-email-limit) |

**Source branch**

| Flag | Example value | What it does |
|---|---|---|
| `githubBranch` | `staging` | Builds and deploys from this branch instead of `main`, and makes the web app URL `https://<githubBranch>.<app-id>.amplifyapp.com`. Changing it later resets the allowed origins to the new URL ([CORS and Allowed Origins](#cors-and-allowed-origins)) |

**Capacity**

| Flag | Example value | What it does |
|---|---|---|
| `enableReservedConcurrency` | `true` | Reserves Lambda concurrency for the public functions, so a traffic spike on the public chat cannot starve the admin functions. Turn it on only after the account's Lambda concurrency quota is at least 350; otherwise the deploy fails |

**Evaluation harness (for developers)**

| Flag | Example value | What it does |
|---|---|---|
| `enableEval` | `true` | Adds the `<PREFIX>-Eval` stack and gives the API its eval signing secret ([EVALS.md](./EVALS.md), [`evals/README.md`](../evals/README.md)) |
| `evalJobRegion` | `us-west-2` | Region for Bedrock evaluation jobs; defaults to the stack Region. A different Region adds `<PREFIX>-EvalJobs` there, and you must bootstrap CDK in that Region too. Only used with `enableEval` |
| `evalJudgeModels` | `us.anthropic.claude-opus-4-6-v1` | Comma-separated judge model or inference profile IDs. The example is the default. Only used with `enableEval` |

Example: the standard deploy plus the two recommended notification flags.

```bash
npx cdk deploy --all \
  --context StackPrefix=<YOUR-STACK-PREFIX> \
  --context environment=dev \
  --context versionNumber=1.0.0 \
  --context githubRepo=knowledge-compass \
  --context alarmEmail=ops@example.org \
  --context lifecycleAlertEmail=ops@example.org \
  --profile <YOUR-PROFILE-NAME>
```

#### Admin emails and the Cognito daily email limit

Cognito emails an administrator when an existing admin adds them with `POST /admin/users` ([Post-Deployment Step 2](#step-2-configure-admin-user)). The email contains a temporary password. Cognito also emails a code if you reset an admin's password from the Cognito console. Public users have no account and never get email from Cognito.

Without `cognitoSesFromEmail`, Cognito sends these emails itself, from `no-reply@verificationemail.com`. That built-in sender has a hard limit:

- **50 emails per day for the whole AWS account.** Every Cognito user pool in the account shares the 50, including pools that belong to other applications.
- The limit cannot be raised. It resets every day at 09:00 UTC.
- Once the day's 50 are used, Cognito sends nothing more until the reset, so a newly added admin may not receive their temporary password.

The built-in sender is fine for a small team that adds a few admins at a time. Use Amazon SES instead when you expect more admin emails than that, when other applications in the same account also send Cognito email, or when you want the emails to come from your own address. To switch to SES:

1. In the Amazon SES console, in the same Region as the stacks, verify the sending address or its domain (**Identities → Create identity**).
2. A new SES account is in the *sandbox*, where it delivers only to verified addresses. Either verify each admin's address as well, or request production access (**Account dashboard → Request production access**).
3. Deploy with `--context cognitoSesFromEmail=<verified address>`, and keep passing it on later deploys.

With SES, the limit becomes your SES sending quota. The flag also moves the user pool to the Cognito Essentials feature plan, which is billed per monthly active user, and SES charges per email (see [Cognito pricing](https://aws.amazon.com/cognito/pricing/) and [SES pricing](https://aws.amazon.com/ses/pricing/)). It also allows email codes as an MFA option, which has no effect while MFA is off in `cdk/lib/api-stack.ts`.

#### Stacks Deployed

The CDK deployment creates the following stacks in dependency order:

| Stack | Description |
|---|---|
| `<PREFIX>-VpcStack` | VPC, subnets, security groups, and VPC endpoints |
| `<PREFIX>-Database` | RDS PostgreSQL instance and RDS Proxy |
| `<PREFIX>-DBFlow` | Database migration Lambda and schema setup |
| `<PREFIX>-CICD` | CodePipeline and the ECR repositories for the crawler and transcriber images |
| `<PREFIX>-Ingestion` | ECS Fargate cluster and task definitions for the crawler and transcriber, the S3 ingest bucket, and the EventBridge relay that reports Transcribe and ECS task results to the knowledge base Lambda |
| `<PREFIX>-Api` | API Gateway (REST + WebSocket) and its WAF, the API, chat and knowledge base Lambda functions, Cognito User Pool, the Bedrock guardrail, and the operational and model lifecycle alarm topics |
| `<PREFIX>-Amplify` | AWS Amplify app that hosts the frontend, and the frontend CodePipeline that builds and deploys it |
| `<PREFIX>-Cost` | Cost Anomaly Detection alerts, plus a monthly budget when `-c monthlyBudgetUsd=<amount>` is set |
| `<PREFIX>-Eval` | Evaluation harness resources; deployed only with `-c enableEval=true` |
| `<PREFIX>-EvalJobs` | Bedrock evaluation job resources in `evalJobRegion`; deployed only with `-c enableEval=true` when that Region differs from the stack Region |

Embeddings and vector search run on pgvector in the RDS database.

### Step 4: Authorize the GitHub Connection and Build the Images

Do this step **while `cdk deploy --all` is still running**, in the AWS console in a browser. Leave the terminal running.

**Why:** AWS cannot read your GitHub fork until you approve it. Until then, the crawler and transcriber images cannot be built, and the `<STACK-PREFIX>-Ingestion` stack waits for them.

**When:** watch the terminal. Once it shows `<STACK-PREFIX>-CICD` as deployed, do the steps below. You have about 14 minutes before the Ingestion stack gives up waiting.

**Who:** the person who authorizes the connection needs enough GitHub rights on the repository owner. Check this before you deploy, because the 14-minute window is short.

| Repository owner | Who can authorize the connection |
|---|---|
| Your personal account (a fork) | You |
| A GitHub organization (for example `UBC-CIC`) | An organization owner, or someone with the **Admin** role on the repository. **Maintain**, **Write** and lower roles are not enough |

For an organization, the **AWS Connector for GitHub** app must also be installed on the organization with the repository included in its repository access (**Organization → Settings → GitHub Apps → AWS Connector for GitHub → Configure**). An organization can have only one installation of this app, so it may already be installed for other projects. If you are not an owner or repository admin, ask one to complete part 1 below while signed in to the AWS console.

The repository owner is the SSM parameter `KC-owner-name` (see [Step 2](#step-2-upload-secrets--parameters)). A connection is tied to the one GitHub installation it was authorized against, so it cannot be moved from a personal account to an organization later. To change owners, create a new connection.

**1. Approve the GitHub connection**

1. Sign in to the AWS console with the same account and Region you are deploying to.
2. In the search bar at the top, type **CodePipeline** and open it.
   ![CodePipeline in the AWS console search bar](media/image.png)
3. In the left menu, expand **Settings**, click **Connections**, and click the **Pending** connection named `<STACK-PREFIX>-CICD-github-org-conn`, for example `KC-CICD-github-org-conn`.
   ![Pending GitHub connection under Settings > Connections](media/image-2.png)
4. Click **Update pending connection**. A GitHub window opens.
5. Sign in to GitHub if asked. Under **GitHub Apps**, pick the installation for the repository owner: your account for a fork, or the organization. If it is not listed, choose **Install a new app** and install it on that owner, selecting the `knowledge-compass` repository.
6. Click **Connect**. Back in the AWS console, the status changes to **Available**.
   ![GitHub connection with status Available](media/image-3.png)

Notes:

- If the Connections list is empty, check the Region selector at the top right. Connections belong to one Region, so they only appear in the Region you are deploying to.
- If a second **Pending** connection, `<STACK-PREFIX>-CICD-github-conn`, is also listed. No pipeline uses it; leave it as it is.

If the connection stays **Pending**, or GitHub shows an error such as "Owner with access to installation must create connection", the GitHub account you used lacks the rights in the table above. Both pipelines fail at their Source stage with "No Branch [main] found" until the connection is **Available** with access to the repository.

**2. Let the images build**

You don't need to do anything else. The deployment starts the `<STACK-PREFIX>-CICD-DockerImagePipeline` pipeline itself, and the terminal continues once both images are built. To follow progress, open **CodePipeline → Pipelines** and select that pipeline.

Each image is scanned for vulnerabilities before it is used. A CRITICAL or HIGH finding stops the build (the allow-list is `ECR_SCAN_ALLOWED_FINDINGS` in `cdk/lib/cicd-stack.ts`).

**3. If the terminal shows the Ingestion stack failed or timed out**

This usually means the connection was approved too late, or the image scan blocked the build.

1. Make sure the connection shows **Available** (part 1 above).
2. In **CodePipeline → Pipelines**, open `<STACK-PREFIX>-CICD-DockerImagePipeline`. If a stage is red, click **View details** to see why, fix it, then click **Release change** at the top right.
3. Wait until the pipeline shows every stage as **Succeeded**. You can confirm in **Amazon ECR → Repositories**: both `<stack-prefix>-cicd-crawler` and `<stack-prefix>-cicd-transcriber` should have an image tagged `latest`.
4. Back in the terminal, from `cdk/`, run the same `npx cdk deploy --all ...` command from [Deploy the stacks](#deploy-the-stacks) again, with the same `--context` values and optional flags. Stacks that already finished are skipped, and the Ingestion, Api and Amplify stacks are created.

You only do this on the first deployment. After that, every push to the deployed branch runs the container pipeline, which tests the code and rebuilds both images, and every push that changes `frontend/` runs the frontend pipeline (see [CICD_PIPELINE.md](./CICD_PIPELINE.md)).

## Post-Deployment

### Step 1: Check the Frontend Deployment

The `<STACK-PREFIX>-Amplify` stack creates the `<STACK-PREFIX>-Amplify-FrontendPipeline` pipeline, which starts on its own and deploys the frontend (5–10 minutes).

1. In **CodePipeline → Pipelines**, open `<STACK-PREFIX>-Amplify-FrontendPipeline` and wait until every stage shows **Succeeded**. If a stage is red, click **View details**, fix the cause, then click **Release change**.
2. In **AWS Amplify**, select `<STACK-PREFIX>-Amplify-amplify` under **All apps**. The app page shows the `Amplify App ID` and the web app domain.

### Step 2: Configure Admin User

To create the first admin user:

1. Open **Amazon Cognito** and select the user pool `<STACK-PREFIX>-Api-UserPool`.
2. Click **Users**, then **Create user**.
3. Enter your email address as the username and email, and a temporary password. The email's domain must be in `/KC/AllowedEmailDomains`; otherwise creation fails with `PreSignUp failed with error Error validating email domain during pre-signup.`
4. Choose **Don't send an email invitation**, then **Create user**. No email is sent, so this does not count toward Cognito's daily email limit.
5. Select the user, click **Add user to group**, and choose `admin`.
6. Sign in at `<web app URL>/admin/login`. At first sign-in you set a new password.

Once one admin exists, add further admins through the API: `POST /admin/users` with `{ "display_name": "...", "email": "..." }` (admin ID token in `Authorization`). It creates the Cognito user, adds it to the `admin` group and records the admin in the database. Cognito emails the new admin a temporary password, which expires after 7 days (Cognito's default). Each of these emails counts toward the 50-a-day limit of Cognito's built-in sender ([Admin emails and the Cognito daily email limit](#admin-emails-and-the-cognito-daily-email-limit)). The email must be in an allowed sign-up domain (`/KC/AllowedEmailDomains`). If the email already has a Cognito account, it is added to the `admin` group instead (response `200` rather than `201`).

### Step 3: Visit Web App

Open the web app URL shown in the Amplify console: `https://<githubBranch>.<app-id>.amplifyapp.com` (`main` by default). Families use this URL directly; administrators sign in at `/admin/login` on the same URL. See the [User Guide](./USER_GUIDE.md).

### Step 4: Add Content

A new deployment has no content, so the assistant cannot give grounded answers until you add some. Sign in to the admin console and add Inclusion Canada's websites, documents and videos from **Overview → Data sources**. Follow [How to Add Each Type of Source](./USER_GUIDE.md#how-to-add-each-type-of-source) in the User Guide for step-by-step instructions for websites, documents, video transcription, and CSV or Markdown files. Then ask a question in the chat to check that the new sources appear under the answer.

### Step 5: Run the Smoke Tests

Walk through this checklist in a browser after the first deployment and after each later deploy. It checks what users and administrators actually do. If a step fails, see [Troubleshooting](#troubleshooting).

**User side**

Open the web app URL in a private or incognito window, so you use the app as a new anonymous visitor.

- [ ] **The home page loads.** It shows the welcome message and the suggested situations, such as "My child keeps getting sent home before lunch".
- [ ] **Chats come back.** Select a suggested situation or type your own. A reply streams in within a few seconds, usually with a follow-up question about your situation.
- [ ] **Chats give guidance.** Answer the follow-up questions. The assistant then gives guidance: practical steps, what to ask the school for, and how to work with the school. Ask about something the content from [Step 4](#step-4-add-content) covers; that answer lists it under its sources.
- [ ] **The chat is renamed.** After the first reply, the conversation under **Earlier conversations** on the left gets a short title about what you discussed, such as "Sent Home Early Repeatedly".
- [ ] **Feedback works.** Next to **Was this helpful?**, click thumbs up or thumbs down and leave a short comment.
- [ ] **Saved chats reopen.** Click **Start a new conversation**, then select the first conversation in the list. Its messages are still there.

**Admin side**

- [ ] **Sign in.** Go to `<web app URL>/admin/login` and sign in with the admin from [Step 2](#step-2-configure-admin-user). The dashboard opens on **Overview**, showing **Users reached**, **Conversations** and **Messages exchanged**.
- [ ] **Content finished processing.** In **Overview → Data sources**, every source you added in [Step 4](#step-4-add-content) shows **Completed**. None shows **Failed**.
- [ ] **Check the search index.** **Search index** shows one active index.
- [ ] **View analytics.** In **Analytics**, choose a range that includes today. **Users reached**, **Conversations** and **Messages exchanged** include the test chat from the user side, the ratings include your thumbs up or down, and your comment appears under the comments. The **Overview** counts have gone up too. Refresh the page if a number has not changed yet.

> **Your deployment is complete.** Everything below is reference. You only need it to add an allowed origin ([CORS and Allowed Origins](#cors-and-allowed-origins)), to fix a problem ([Troubleshooting](#troubleshooting)), or to remove the deployment ([Cleanup](#cleanup)).

### CORS and Allowed Origins

**What CORS is.** A browser treats each *origin* (the scheme, host and port of a page, such as `https://main.d1234abcd.amplifyapp.com`) as a separate site. A page can send a request to another origin, but by default the browser does not let the page read the response. Cross-Origin Resource Sharing (CORS) is how a server tells the browser which other origins may read its responses: it returns an `Access-Control-Allow-Origin` header that names the allowed origin.

For some requests, such as ones that carry an `Authorization` header or a JSON body, the browser first sends a *preflight*: an `OPTIONS` request asking whether the real request is allowed. If the preflight response does not name the page's origin, the browser never sends the real request.

**Why this app needs it.** The web app and the API are on different origins. The app is served from `amplifyapp.com`, the REST API from `execute-api.<region>.amazonaws.com`, and admin document uploads go straight from the browser to the S3 ingest bucket. Without CORS headers, the browser would block every API response, and the app could neither load nor chat.

**Why it is an allow-list, not `*`.** Allowing every origin would let any other website call your API from its visitors' browsers and read the answers, for example to embed your assistant in its own pages. Those requests would come from many visitors' IP addresses, so the per-IP WAF limits would not stop them. The stack allows only the origins you list, and it never sends `*`, even if `*` is put in the list.

**How it works in this deployment.**

- The allowed origins are a comma-separated list in the SSM parameter `/<STACK-PREFIX>-Api/API/AllowedOrigins`. The Amplify stack writes the web app URL into it.
- The Lambda functions return `Access-Control-Allow-Origin` only when the request's origin is in the list. A running function keeps the list it read when it started, so a change reaches each function as Lambda starts new instances of it.
- API Gateway answers preflight requests and its own error responses (such as 401 or 429) without calling a Lambda, so it can return only one origin. It uses the web app URL, held in the `allowedOrigin` stage variable. API deployments refresh that variable from the first entry in the list, so keep the web app URL first.
- The S3 ingest bucket accepts browser uploads from the web app URL only.
- If the web app URL changes (a new Amplify app, or a different `githubBranch`), the Amplify stack replaces the whole list with the new URL. Add any other origins again afterwards.

#### Adding Custom Allowed Origins

To allow another origin, read the current value and write it back with the new origin appended (comma-separated, no trailing slashes), keeping the web app URL first:

```bash
aws ssm get-parameter \
  --name "/<STACK-PREFIX>-Api/API/AllowedOrigins" \
  --profile <YOUR-PROFILE-NAME> \
  --query Parameter.Value --output text

aws ssm put-parameter \
  --name "/<STACK-PREFIX>-Api/API/AllowedOrigins" \
  --value "https://main.abc123.amplifyapp.com,https://your-custom-domain.com" \
  --type String \
  --overwrite \
  --profile <YOUR-PROFILE-NAME>
```

<details>
<summary>PowerShell version of the allowed origins</summary>

```powershell
aws ssm get-parameter `
  --name "/<STACK-PREFIX>-Api/API/AllowedOrigins" `
  --profile <YOUR-PROFILE-NAME> `
  --query Parameter.Value --output text

aws ssm put-parameter `
  --name "/<STACK-PREFIX>-Api/API/AllowedOrigins" `
  --value "https://main.abc123.amplifyapp.com,https://your-custom-domain.com" `
  --type String `
  --overwrite `
  --profile <YOUR-PROFILE-NAME>
```

</details>

An added origin is accepted by the Lambda functions, but preflight and error responses still name only the web app URL. A page on the added origin therefore fails the preflight for authenticated or JSON requests. Serving the web app itself from a custom domain also needs that domain in the `allowedOrigin` stage variable and in the ingest bucket's CORS rules, both set in `cdk/lib/amplify-stack.ts`.

## Troubleshooting

**CDK deployment fails with "Resource already exists"**

Another deployment uses the same names. Delete those resources or use a different stack prefix.

**CloudFormation validation error during ResourceExistenceCheck referencing CICD ARNs**

On a first deployment, IAM policy statements can reference the pipeline and ECR resources before they exist. Authorize the GitHub connection, run the pipeline and redeploy, as in [Step 4](#step-4-authorize-the-github-connection-and-build-the-images).

**Database stack fails with "Cannot find version 16.x for postgres"**

The PostgreSQL minor version is pinned in `cdk/lib/database-stack.ts` (`postgresVersion`, currently 16.15). RDS stops offering older minor versions for new instances over time. List the versions your Region offers, then set `postgresVersion` to one of them and redeploy:

```bash
aws rds describe-db-engine-versions --engine postgres --engine-version 16 \
  --query "DBEngineVersions[].EngineVersion" --output text
```

On an existing database, a higher version upgrades it in place on the next deploy (short outage, no downgrade). Run `npx cdk diff` first.

**CORS errors in the browser**

Check that the Amplify URL is the first entry in `/<STACK-PREFIX>-Api/API/AllowedOrigins`. A page on any other origin fails the REST API's preflight even when it is in the list ([CORS and Allowed Origins](#cors-and-allowed-origins)).

**Text generation Lambda fails with a parameter not found error**

Create the `/KC/LLM/HaikuArn` SSM parameter ([Step 2](#step-2-upload-secrets--parameters)).

**The first chat fails with `AccessDeniedException` from Bedrock**

On a new AWS account, two one-time Bedrock steps can block calls to Claude. The `lambdaTextGen` CloudWatch logs show which one:

- **Anthropic use-case form not submitted.** Anthropic requires use-case details once per account (or once for the AWS Organizations management account) before any Claude model can be called. In the Amazon Bedrock console, open **Model catalog**, select any Anthropic model and submit the form. Access is granted right after submission ([Bedrock model access](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)).
- **AWS Marketplace subscription not created.** Claude is a third-party model, so the first call in an account starts an AWS Marketplace subscription in the background, which can take up to 15 minutes. The text generation role already has `aws-marketplace:ViewSubscriptions` and `aws-marketplace:Subscribe` for this (`cdk/lib/api-stack.ts`). If the error says the caller is not authorized to perform the required AWS Marketplace actions, a Service Control Policy or permissions boundary in your organization is probably denying those actions; ask your AWS administrator to allow them or to subscribe to the model for the account ([Resolve AWS Marketplace permission errors](https://repost.aws/knowledge-center/bedrock-resolve-marketplace-permission)).

Amazon Titan Text Embeddings V2 is an Amazon model and needs neither step. After fixing either one, wait a few minutes and send a new message.

**Knowledge base ingestion fails or returns no results**

- Verify the `<PREFIX>-Ingestion` stack deployed successfully and both container images are in ECR.
- Check the data source's status and error message in the admin dashboard, then the `lambdaKnowledgeBase` CloudWatch logs.
- For websites and videos, check the crawler or transcriber ECS task logs in CloudWatch.
- Confirm an embedding space is active (admin dashboard → **Search index**). See [`KNOWLEDGE_BASE_DOCUMENTATION.md`](./KNOWLEDGE_BASE_DOCUMENTATION.md).

## Cleanup

### Taking down the deployed stack

Follow these steps in order, and wait for each stack to finish deleting before starting the next.

1. **Disable RDS deletion protection:** in **Amazon RDS → Databases**, select the stack's database instance, click **Modify**, clear **Deletion protection**, then **Continue** and **Modify DB instance**. Wait for the change to finish.

2. **Delete the CloudFormation stacks** in this order:
   - `<STACK-PREFIX>-EvalJobs` and `<STACK-PREFIX>-Eval` (only if deployed with `enableEval`)
   - `<STACK-PREFIX>-Cost`
   - `<STACK-PREFIX>-Amplify`
   - `<STACK-PREFIX>-Api`
   - `<STACK-PREFIX>-Ingestion` (deletes the ingest bucket and its contents)
   - `<STACK-PREFIX>-CICD`
   - `<STACK-PREFIX>-DBFlow`
   - `<STACK-PREFIX>-Database`
   - `<STACK-PREFIX>-VpcStack`

3. **Delete the secrets** in Secrets Manager: `KCSecrets`, any database credentials the stack created, and `github-personal-access-token` if it is left over from a deployment that predates the frontend pipeline.

4. **Delete the SSM parameters:** `KC-owner-name`, `/KC/AllowedEmailDomains`, `/KC/LLM/HaikuArn`, `/<STACK-PREFIX>-Api/API/AllowedOrigins`, and the parameter named by `lifecycleAlertEmailParam` if you created one.

5. **Delete the retained resources.** These survive stack deletion by design:
   - Cognito user pool `<STACK-PREFIX>-Api-UserPool`: turn off its deletion protection, then delete it.
   - KMS key described as `<STACK-PREFIX>-Api API Gateway and WAF log encryption`: schedule its deletion after the log groups below are gone.
   - CloudWatch log groups for REST API access logs, WebSocket access logs, `aws-waf-logs-<STACK-PREFIX>-Api`, and the VPC flow logs.
   - ECR repositories `<stack-prefix>-cicd-crawler` and `<stack-prefix>-cicd-transcriber` (lowercase).
   - The final RDS snapshot taken when the database was deleted (**Amazon RDS → Snapshots**), once you no longer need the data.

6. **Check for leftovers that still cost money:** RDS instances and snapshots, NAT gateways, Elastic IPs, S3 storage, and CloudWatch log groups (including the `/aws/lambda/*` groups, which keep their 90-day retention after deletion).
