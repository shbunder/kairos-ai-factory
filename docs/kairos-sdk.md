# The kairos-sdk

What a project makes its own pages of. A page is panels in columns, as everywhere in Kairos. You do not write markup for it: you say which panels there are and what is in them, and Kairos draws them, in light and dark, on a screen and on a phone.

You seldom write one yourself. Tell Design or the orchestrator what you want to see; they make it, say which agent keeps it true, and take it away when it is no longer needed. Bringing a project into Kairos makes its first ones.

## A page

An agent saves it with the tool `save_screen`, with the kind `panels`:

```json
{
  "columns": [
    {"width": 2, "panels": [
      {"title": "Open bugs", "parts": [{"part": "tickets", "type": "bug"}]}
    ]},
    {"panels": [
      {"title": "Last run", "parts": [
        {"part": "facts", "items": [{"label": "Passed", "value": "41 of 44"}]},
        {"part": "text", "text": "Three fail on the **new** importer."}
      ]},
      {"tabs": [
        {"title": "Runs", "parts": [{"part": "entries"}]},
        {"title": "Why", "parts": [{"part": "text", "text": "We run it after every merge."}]}
      ]}
    ]}
  ]
}
```

- **Columns:** one or two, beside each other. `width` is 1, 2 or 3: how wide one is compared with the other. With too little room, as on a phone, they stand under each other. There are no more than two, because the chat is often open too and more than three things side by side is too much to take in.
- **Panels:** one to three in a column. A panel has a `title` and `parts`. Or it has `tabs`, one to four, each with a title and parts.

## The parts

| Part | For | What it takes |
|---|---|---|
| `text` | Words | `text`, in Markdown |
| `notice` | One thing to know first | `text`, and perhaps `tone` |
| `facts` | A few names with their value | `items`: `label`, `value`, perhaps `note` |
| `table` | Rows to compare | `columns`, and `rows` with one value for each column |
| `list` | Things to open or go through | `items`: `title`, perhaps `text`, `link`, `tone` |
| `bars` | Numbers beside each other | `items`: `label`, `value`, perhaps `of` (the whole) and `note` |
| `pictures` | Uploaded pictures | `items`: `file`, perhaps `title`, `text`, `link` |
| `tickets` | Tickets as they are on the board now | Perhaps `state`, `type`, `area`, `milestone`. With none: all that are open |
| `entries` | What was added to this page, the newest first | Perhaps `columns` and `most` |

A `tone` is `good`, `wait` or `trouble`. A `link` starts with `https://` or `http://`.

`tickets` and `entries` stay up to date without saving the page again. A session adds an entry with `post_to_screen`: one row, by column name. Use it for what keeps growing, such as a line for every test run.

The hub refuses a page with something else in it, and says which panel and which part is wrong. There are no buttons: what a page shows is written by an agent, and a button would act as you.

## What makes a page good

These come from the guidance of Material Design. An agent gets them together with the parts.

- One page answers one question. The answer stands first, at the left, and what supports it beside it.
- One panel is enough for most pages. Take a second for what is read by itself, not to group things.
- A panel has a line around it, so nothing in it has. Group with a title and space.
- Tabs are for things of the same kind, of which you need one at a time.
- Say each thing once. Leave out what is empty, what never changes and what nobody acts on.
- Colour is for what needs somebody, with words beside it.
- Titles are one to three words, with a capital only at the beginning.

## When this is not enough

A page can also be HTML of its own, with the kind `page`. It is shown in a sealed frame: it can draw anything and reach nothing, neither Kairos nor the internet. It gets the style of Kairos: the colours (`var(--surface)`, `var(--text)`, `var(--dim)`, `var(--line)`, `var(--bronze)`, `var(--alive)`, `var(--trouble)`) and the classes `btn`, `field`, `table`, `chip` and those of the parts. It stands in a panel already, so it draws none. They are in `src/kairos/web/sdk.css`, which the pages of Kairos itself use too. Use those and no colours of your own, so that the page is right in light and in dark.
