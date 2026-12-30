"""An edit of an assignee, a branch or blocked-by says what it was and what it is now, in the words and in the
names of the activity line. A new ticket says the state it was added in."""

from typing import Any

from kairos import tickets_write
from kairos.store import Store
from kairos.who import OWNER


def lines(store: Store, key: str) -> list[dict[str, Any]]:
    return store.all(
        'SELECT kind, text, names FROM activity WHERE project = ? AND ticket = ? ORDER BY id', 'thing', key
    )


def test_a_new_ticket_says_the_state_it_was_added_in(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    (new,) = [line for line in lines(store, 'T-1') if line['kind'] == 'new']
    assert new['names']['state'] == 'Ready'


def test_giving_a_ticket_keeps_who_it_was_given_to_before(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='builder')
    tickets_write.edit(store, OWNER, project, 'T-1', assignee='')
    assigns = [line for line in lines(store, 'T-1') if line['kind'] == 'assign']
    first, again = assigns
    assert first['names'] == {'for': first['names']['for'], 'from': 'nobody'}
    assert first['text'] == f'Given to {first["names"]["for"]}. It was given to nobody.'
    assert again['names'] == {'for': 'nobody', 'from': first['names']['for']}
    assert again['text'] == f'Given to nobody. It was given to {first["names"]["for"]}.'


def test_a_branch_change_keeps_the_branch_it_was_and_the_one_it_is(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.edit(store, OWNER, project, 'T-1', branch='story/T-1')
    tickets_write.edit(store, OWNER, project, 'T-1', branch='main')
    first, second = [line for line in lines(store, 'T-1') if line['kind'] == 'edit']
    assert first['names'] == {'branch_from': '', 'branch_to': 'story/T-1'}
    assert first['text'] == 'Changed branch. The branch was none and is story/T-1'
    assert second['names'] == {'branch_from': 'story/T-1', 'branch_to': 'main'}
    assert second['text'] == 'Changed branch. The branch was story/T-1 and is main'


def test_a_blocked_by_change_keeps_what_it_waited_for_and_what_it_waits_for_now(
    store: Store, project: str
) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2')
    tickets_write.add(store, OWNER, project, 'Three', key='T-3')
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2'])
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-2', 'T-3'])
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=[])
    first, second, third = [line for line in lines(store, 'T-1') if line['kind'] == 'edit']
    assert first['names'] == {'blocked_by_from': '', 'blocked_by_to': 'T-2'}
    assert first['text'] == 'Changed blocked by. It was blocked by nothing and is blocked by T-2'
    assert second['names'] == {'blocked_by_from': 'T-2', 'blocked_by_to': 'T-2, T-3'}
    assert second['text'] == 'Changed blocked by. It was blocked by T-2 and is blocked by T-2, T-3'
    assert third['names'] == {'blocked_by_from': 'T-2, T-3', 'blocked_by_to': ''}
    assert third['text'] == 'Changed blocked by. It was blocked by T-2, T-3 and is blocked by nothing'


def test_a_change_of_other_words_says_only_what_changed(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.edit(store, OWNER, project, 'T-1', title='Two', area='data')
    (edit,) = [line for line in lines(store, 'T-1') if line['kind'] == 'edit']
    assert edit['text'] == 'Changed title, area'
    assert edit['names'] == {}
