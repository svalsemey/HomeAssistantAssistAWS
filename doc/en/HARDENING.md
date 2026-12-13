# HARDENING

This skill needs a Home Assistant instance that can be reached from the Internet, and it lets Alexa hold a credential for that instance. The function enforces a number of guardrails by itself; the rest of this page lists the settings that only the deployment can guarantee.

## Table of Contents
1. [What the function enforces](#what-the-function-enforces)
2. [Home Assistant](#home-assistant)
3. [AWS Lambda](#aws-lambda)
4. [Amazon and Alexa](#amazon-and-alexa)
5. [Releases and dependencies](#releases-and-dependencies)

---

## What the function enforces
- **One destination for the credential.** `home_assistant_url` must be an `https://` URL. The access token received from Alexa is only sent there, redirects are refused, and a request without a token never reaches Home Assistant. No token is read from the environment variables.
- **Locale files are data.** Only the known strings are read from the `.lang` files; they cannot change the configuration.
- **Speech cannot carry remote content.** Plain text returned by Home Assistant is escaped. SSML is reduced to the tags and attributes Alexa documents, without `<audio>`, the only tag that makes Alexa fetch a file.
- **Conversations stay out of the logs.** What is said to the skill and what Home Assistant replies are only logged when `debug` is `True`.
- **No third-party content on screens.** The launch screen only refers to your own Home Assistant URL.
- **Per-session state.** The conversation with Home Assistant is tied to the Alexa session; nothing about a request is kept for the next one.
- **Optional skill check.** When `skill_id` is set, requests addressed to any other skill are rejected.

## Home Assistant
- **Keep it up to date.** The instance is exposed to the Internet: apply security releases as soon as they are published.
- **Expose as little as possible.** The function only calls `POST /api/conversation/process` and, at launch, `GET /api/states/<assist_input_entity>`. Account linking uses the `/auth/authorize` and `/auth/token` addresses entered in the Alexa developer console, together with the files of the Home Assistant login page. A reverse proxy in front of the instance can refuse everything else; watch its access log during a first account linking to complete the list. Opening the dashboard on an Echo Show needs the whole frontend.
- **Link a dedicated account.** Create a Home Assistant user for Alexa, not an administrator, protected by [multi-factor authentication](https://www.home-assistant.io/docs/authentication/), and link the skill with it. Removing that user withdraws the access held by Alexa without touching your own account. Keep in mind that [permissions are not enforced per entity](https://developers.home-assistant.io/docs/auth_permissions): the token can control any entity, whatever is exposed to Assist.
- **Review what Assist can do.** Everything said to the skill is carried out with the linked account, by anyone within earshot. Check the list under `Settings` > `Voice assistants` > `Expose`: [covers such as garage doors and gates are exposed by default](https://www.home-assistant.io/voice_control/voice_remote_expose_devices/), locks and alarm control panels are not. Leave out anything that should not be opened by voice.

## AWS Lambda
- **Keep the Skill ID verification of the Alexa trigger enabled**, as [recommended by Amazon](https://developer.amazon.com/en-US/docs/alexa/custom-skills/host-a-custom-skill-as-an-aws-lambda-function.html), and set the `skill_id` environment variable as a second check.
- **Leave `debug` unset** in normal operation, and never store a Home Assistant token in the environment variables.
- **Set a retention period** on the log group of the function (`/aws/lambda/<function name>`): [by default, CloudWatch Logs keeps log data indefinitely](https://docs.aws.amazon.com/AmazonCloudWatch/latest/DeveloperGuide/ViewingLogData.html).
- **Set the function timeout** to what your conversation agent needs. The function gives Home Assistant the remaining time, minus one second, and answers with a "too long" message instead of being interrupted.

## Amazon and Alexa
- **Protect the Amazon account.** Any device or app signed in to the account that owns the skill can use it: turn on two-step verification.
- **Choose what Amazon keeps.** Requests to the skill are processed by Alexa in the cloud. The retention of voice recordings and transcripts is set in the Alexa app under `More` > `Alexa Privacy`.
- **Weigh the optional features.** `home_assistant_room_recognition` adds the identifier of the Alexa device to the text sent to the conversation agent, and its setup turns on the conversation debug log of Home Assistant. The conversation starter relies on [Alexa Media Player](https://github.com/alandtse/alexa_media_player), which uses an unofficial Alexa API.

## Releases and dependencies
- **Hash-pinned dependencies.** `lambda_functions/requirements.txt` pins every dependency by version and hash; `scripts/build_package.sh` refuses anything else and installs the wheels built for the Lambda runtime. No bytecode is shipped, as [advised by AWS](https://docs.aws.amazon.com/lambda/latest/dg/python-package.html).
- **Attested releases.** The `Release` workflow runs the tests, builds the package and publishes it with its SHA-256 checksum and a [build provenance attestation](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations). The [installation guide](INSTALLATION.md#add-code-to-the-lambda-function) gives the commands that check both.
- **Automated updates.** Dependabot proposes updates of the dependencies and of the workflow actions once a release is 7 days old; the tests run on every pull request.
- **On a fork**, workflows and Dependabot updates are disabled until you turn them on, from the `Actions` tab and from the security settings of the repository.
