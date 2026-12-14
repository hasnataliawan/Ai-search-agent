# Power BI dashboard

Every version logs the same columns, so one report design works for all three:

| Version | Data source in Power BI |
|---|---|
| Python | `python -m triage export-csv tickets.csv` → *Get data → Text/CSV* |
| n8n | *Get data → PostgreSQL database* → server `localhost`, database `triage`, table `tickets` |
| Power Automate | *Get data → Excel workbook* (or SharePoint folder) → `tickets.xlsx`, table `Tickets` |

Power BI Desktop is free and runs on Windows. On a Mac, use the Power BI web service with a work or school
account, or a Windows virtual machine.

## Data model
1. In Power Query, set column types: `created_at` → Date/Time, `needs_human` → True/False
   (in the CSV it is `1`/`0`), and everything else → Text.
2. Add a date column for daily trends: *Add column → Date → Date only* on `created_at`.
3. Optionally, add a small table `PriorityOrder` (P1=1 … P4=4) and use *Sort by column*, so P1 comes first in visuals.

## Measures (DAX)
```DAX
Tickets = COUNTROWS ( tickets )

Needs human % =
DIVIDE ( CALCULATE ( [Tickets], tickets[needs_human] = TRUE () ), [Tickets] )

P1 tickets = CALCULATE ( [Tickets], tickets[priority] = "P1" )

AI fallback % =
DIVIDE ( CALCULATE ( [Tickets], tickets[classifier] <> "claude" ), [Tickets] )

Created in Jira % =
DIVIDE ( CALCULATE ( [Tickets], NOT ISBLANK ( tickets[external_key] ) ), [Tickets] )
```

## One-page report
- **Cards:** Tickets, P1 tickets, Needs human %, AI fallback %
- **Stacked bar:** Tickets by `category`, legend `priority`
- **Line chart:** Tickets by date
- **Bar:** Tickets by `team` (the workload per resolver group)
- **Donut:** Tickets by `language` (shows that the Finnish tickets are handled too)
- **Table:** latest tickets: created_at, priority, title, team, external_key, needs_human
- **Slicers:** date range, team

## Talking points
- "Needs human %" and "AI fallback %" are your **quality metrics** for the automation. If either rises,
  something changed (new kinds of tickets, an API problem).
- Category × priority shows where the **workload and risk** are. That is the conversation you have with a
  service desk manager when you propose more automation.
