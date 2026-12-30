# How the page is laid out

For who changes the web page of Kairos. Pages that projects make follow these rules too: see `kairos-sdk.md`.

## The bar

There is one bar, at the top of every page, and nothing else around the page: no bar of icons and no line at the bottom.

1. **From left to right it holds** the project, with a menu that has *All projects* in it; the four words that every project has, Board, At work, Documents and History; Kairos's field; the pages the project made itself; *Talk* with the orchestrator, for who may; and *Settings*. A home page or settings without a project have no words of a project.
2. **The word that is open is the title.** A page does not say its own name again under it. A screen reader hears the name as a heading.
3. **The field stands at the same pixels on every page** of one width: the home page, the first day and an open talk too. What stands beside it folds or is cut off, and never pushes it.
4. **A project's own pages keep their order.** As many stand in the bar as there is room for, and the others under *6 more*, each with when it changed. The page that is open always stands in the bar, in the last place when it is one of the others, so *6 more* never looks open. With no room for any, all of them stand under one word, which is the name of the open page. The order is the owner's, the same on every device, and never changes by itself: a new page comes last, and *Change the order* at the end of that word's list moves one by dragging, by touch or with the arrow keys. A page made for a ticket steps back under *Of finished tickets*, at the end of the list, when that ticket is done or dropped, unless it is open; the owner can put it back there.
5. **What is no page of its own**: the links stand at the end of the list of Documents. A branch stands with its ticket, and one without a ticket in the settings of the project. Machines and plans stand on At work and in the settings. An old address goes on working (`moved.js`).
6. **On a phone**, and in every window up to 960 pixels wide, the project and the words stand at the top, with *Pages* as the fifth word when the project made any. Kairos stands in a bar at the bottom, where the thumb is.

## Kairos in the field

7. **He finds and does.** The field finds tickets, documents and pages, those a project made too, from every page, and does what the buttons do. *Do* stands before *Found*, what belongs to what you look at first, and Enter takes the row that is lit. The key of a ticket alone only finds. A > at the start shows only what can be done. What stops or changes something asks once more in the same window and says what happens to the work, with the keyboard on *Leave it*, so Enter alone never does it. What somebody may not do is not shown. **A button that does something goes in the list of `acts.js`**, which the buttons (`Does`) and the field both read; `tests/test_doing.py` fails on one that is not there and does not say why. It opens when somebody presses it or Ctrl K. He never opens a window by himself, and makes no sound.
8. **His line and his face come from what the hub knows**, in plain code (`face.js`): *Waits* when something waits for you, *Worried* when a machine that is off holds work up or a project stands still, *Asleep* when no machine is on, and *Still* when everything goes well. The line says the same in words. What waits for you comes first, with what is wrong behind it, short enough to be read whole in a narrow field. On the home page the line only says what the field is for, as the headline there says the rest. When the hub does not answer, it says so everywhere.

## What stands on a page

9. **All content stands in a panel, and there are one to three side by side.** The talk is one of them. Less than 840 pixels of room: one.
10. **Panels differ from what is around them by their tone, not by a line.** The same holds for a card in a panel. Only three things have a line around them: a field, a button, and a window that floats over the page. Group with space, then with a title, then with a tone. A panel never holds or covers another one.
11. **An item takes the place of its list** when there is no room for both, with a way back at the top. Going back brings you where you were on it.
12. **The facts about a thing stand beside it**, in a narrow column, or under it with too little room. They look like text until you point at them.
13. **There are three sizes of text**: 14 for everything, 16 for a title and for what you type on a phone, 24 for a headline and for numbers that are the point of a page. Weight and tone do the rest. All text can be read: 4.5 to 1 or more against what is behind it, in both looks.
14. **Bronze means only that something waits for you**, so the filled bronze button stands only where you are needed. The other main button of a page is dark on light, or light on dark. Others have a line, or are text. *New ticket* has a line.
15. **Red means only trouble**, with the reason in words beside it. Green is alive. There are always words or a shape with a colour. A project has a colour of its own, which says only which project it is: it stands on small marks and on the pillar that divides the compute, always with the name, and is never near those three.
16. **An icon stands only where it is quicker than the word**, such as the cross that closes. An icon alone has a name for who cannot see it.
17. **Nothing moves by itself** but the wave of who is at work and Kairos, who blinks. With reduced motion they do not either.

## Words and choices

18. **Say each thing once.** No box for what is empty, no count twice, nothing that never changes. A page with nothing on it says so once, under a small column; a broken column stands where it cannot be shown.
19. **Only what must be answered now interrupts.** A dialog has two actions, named by what they do. What is only news does not get one.
20. **There are no tabs.** A page with subpages shows them in a list at the left, as Documents does, with the open one marked. On a phone that list is one word above the page: the name of the open one, which opens the others. In a panel with several parts, its title is such a word. All of it is one part, `menu.js`: use `Subpages` for a page and `Choose` for a panel.
21. **Text is 40 to 80 characters wide**, and nothing is cut off that has room elsewhere. Something to press is at least 44 pixels high on a phone and 28 with a mouse.

## Settings

22. **All settings are one page** with a list at the left: *You and your devices*, *People*, *Claude Code*, and for each project *Project*, *Flow*, *Agents* and *Jobs*.
23. **A setting is a row that says what holds now** and opens in its place to change it. One row of a project is open at a time, and no field stands outside an open row. `rows.js` has the parts: `Row`, `Flat` for a row with its control on it, `Part` for a few rows with a title, `Adder` for what gets a name.
24. **What is changed of a project waits for *Save***, in a line at the bottom that is there only then and names what is not saved. The four pages of a project share it. Leaving them with something not saved asks once (`unsaved.js`). What is chosen for this device, for a person or for the machines counts at once.

Look at every change in the dark and the light look, at 1440, 1000 and 390 pixels wide, with nothing in it and with a lot. `tests/test_frame.py` holds the bar, the field, the sizes and the contrast on every page; a new page is added to `tests/frame_data.py`.
