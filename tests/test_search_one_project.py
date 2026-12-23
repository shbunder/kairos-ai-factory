"""A search in one project finds its hits, whatever the other projects hold."""

from kairos import docs, projects
from kairos.store import Store
from kairos.who import OWNER

REPO = 'https://github.com/someone/other.git'


def test_a_search_in_one_project_is_not_cut_short_by_the_others(store: Store, project: str) -> None:
    projects.create(store, OWNER, 'other', 'Other', 'Also things.', REPO, {'prefix': 'O'})
    for number in range(70):  # more matches in another project than the search keeps
        docs.save(store, OWNER, 'other', f'notes/widget-{number}', f'The widget number {number}.')
    docs.save(store, OWNER, project, 'notes/widget', 'The one widget of this project.')
    found = docs.search(store, OWNER, 'widget', project)
    assert [(row['project'], row['ref']) for row in found] == [(project, 'notes/widget')]
