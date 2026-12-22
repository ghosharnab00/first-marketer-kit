# Borrow my AI helpers

Four helpers for a small company's first marketing jobs, as a Claude Code plugin.

```
/plugin marketplace add ghosharnab00/first-marketer-kit
/plugin install first-marketer-kit@first-marketer-kit
```

| Helper | You give it | You get |
|---|---|---|
| `/first-marketer-kit:homepage-check` | Your website address | What a new visitor misses, three fixes and three headlines |
| `/first-marketer-kit:case-study-draft` | A customer call transcript | A draft with real quotes, every fact still to confirm, and a founder post |
| `/first-marketer-kit:clips-and-posts` | A webinar or talk transcript | A cut list with an opening question, and a post for each clip |
| `/first-marketer-kit:founder-post-calendar` | Sales call notes | A month of posts built on what buyers really ask |

## What you need

All four run in Claude Code.

| Helper | You need | Connectors |
|---|---|---|
| Homepage check | Your website address | None |
| Case study draft | A call transcript or notes | Optional: your CRM, call recorder, Slack or Gmail |
| Clips and posts | A transcript with timestamps | None |
| Founder post calendar | Call notes, ideally from 3 or more calls | Optional: your CRM, call recorder, Slack or Gmail |

Connectors are added at https://claude.ai/customize/connectors. Claude Code picks them up when you sign in with the same Claude account, and `/mcp` lists them.

This version does not cut video. It gives you a cut list for your own editor. The kit on the main branch of the GitHub repository also cuts the files.

The homepage check asks nothing first. The other three ask up to three questions about your product once and save the answers.

It never sends or posts anything, and it does not make up numbers or quotes.

## Your data

The plugin has no server and collects nothing. It works on the files and pages you give it, and writes drafts to your own folder. The homepage check fetches the address you give it. If you connect a CRM, call recorder, Slack or Gmail, two helpers can read calls from it, and they never write to it.
