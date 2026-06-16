#!/usr/bin/env python3

from typing import NamedTuple, Final, Optional
from enum import StrEnum
from pathlib import Path
from os.path import join as join_path

import os
import re
import sys
import git
import yaml
import shutil
import argparse
import requests

class Boolish(StrEnum):
    Yes = 'Yes'
    MostlyYes = 'Yes*'
    MostlyNo = 'No*'
    No = 'No'
    Unknown = '?'

    @staticmethod
    def parse_optional(value: str) -> Optional["Boolish"]:
        value = value.strip()

        if not value or value == '-':
            return None

        return Boolish(value)

def is_rather_true(value: Optional[Boolish]) -> bool:
    match value:
        case Boolish.Yes | Boolish.MostlyYes:
            return True

        case _:
            return False

def is_rather_false(value: Optional[Boolish]) -> bool:
    match value:
        case Boolish.No | Boolish.MostlyNo:
            return True

        case _:
            return False

def str_optional_boolish(value: Optional[Boolish]) -> str:
    if value is None:
        return '-'

    return str(value)

Yes: Final[Boolish] = Boolish.Yes
No: Final[Boolish] = Boolish.No
MostlyYes: Final[Boolish] = Boolish.MostlyYes
MostlyNo: Final[Boolish] = Boolish.MostlyNo

class AIContribPolicies(NamedTuple):
    project_name: str
    project_url: str
    policy_name: str
    policy_url: str

    allows_ai: Boolish
    disclosure_required: Optional[Boolish]
    copyright_statement: Optional[Boolish]
    human_in_the_loop: Optional[Boolish]
    notes: Optional[str]; "Markdown"

AI_CONTRIBUTIONS_README_MD_URL = 'https://github.com/melissawm/open-source-ai-contribution-policies/raw/refs/heads/main/README.md'
SLOPFREE_SOFTWARE_REPO = 'https://codeberg.org/brib/slopfree-software-index.git'

EXPECTED_COLUMNS = [
    'Project', 'Policy link', 'AI?', 'Disclosure required', 'Copyright statement', 'Human in the loop', 'Notes'
]

LINK_PATTERN = re.compile(r'\A\s*\[(?P<text>(?:[^\[\]]|\[[^\[\]]*\])*)\]\((?P<url>(?:[^()]|\([^()]*\))*)\)[\s:]*\Z')

def parse_markdown_link(link: str) -> tuple[str, str]:
    m = LINK_PATTERN.match(link)
    if m is None:
        raise ValueError(f'Could not parse Markdown link in: {link!r}')

    return m.group('text'), m.group('url')

def load_ai_contrib_policies() -> list[AIContribPolicies]:
    res = requests.get(AI_CONTRIBUTIONS_README_MD_URL)
    res.raise_for_status()
    body = res.text

    lines = body.splitlines()

    lines_iter = iter(lines)
    for line in lines_iter:
        if line == '## Policies':
            break
    else:
        raise ValueError("Couldn't find Policies section")

    for line in lines_iter:
        line = line.strip()
        if line:
            break
    else:
        raise ValueError("Couldn't find Policies table")

    columns = [column.strip() for column in line.split('|')]

    if len(columns) != len(EXPECTED_COLUMNS):
        raise ValueError("Couldn't find Policies table")

    if not all(actual.casefold() == expected.casefold() for actual, expected in zip(columns, EXPECTED_COLUMNS)):
        raise ValueError(f"Table has unrecognized columns: {columns!r}")

    delim = next(lines_iter).strip()
    assert delim.startswith('-')

    policies: list[AIContribPolicies] = []

    for line in lines_iter:
        line = line.strip()

        if not line or line.startswith('#'):
            break

        row = [cell.strip() for cell in line.split('|')]

        project_name, project_url = parse_markdown_link(row[0])
        policy_name, policy_url = parse_markdown_link(row[1])

        allows_ai = Boolish(row[2])
        disclosure_required = Boolish.parse_optional(row[3])
        copyright_statement = Boolish.parse_optional(row[4])
        human_in_the_loop = Boolish.parse_optional(row[5])

        if len(row) >= 7:
            notes = row[6].strip()
            if not notes or notes == '-':
                notes = None
        else:
            notes = None

        policies.append(AIContribPolicies(
            project_name = project_name,
            project_url = project_url.rstrip('/'),
            policy_name = policy_name,
            policy_url = policy_url,
            allows_ai = allows_ai,
            disclosure_required = disclosure_required,
            copyright_statement = copyright_statement,
            human_in_the_loop = human_in_the_loop,
            notes = notes,
        ))

    return policies

class SlopfreeEntry(NamedTuple):
    name: str
    category: str
    ai_policy_url: str
    url: Optional[str] = None
    description: Optional[str] = None
    comment: Optional[str] = None

SLOPFREE_DIR = join_path(os.path.dirname(os.path.abspath(__file__)), 'slopfree-software-index')

def load_slopfree_software_index() -> list[SlopfreeEntry]:
    try:
        shutil.rmtree(SLOPFREE_DIR)
    except FileNotFoundError:
        pass

    repo = git.Repo.clone_from(SLOPFREE_SOFTWARE_REPO, SLOPFREE_DIR, depth=1)

    entries: list[SlopfreeEntry] = []

    for entry_git in repo.git.ls_files('-z', 'entries').removesuffix('\0').split('\0'):
        entry_path = Path(join_path(SLOPFREE_DIR, entry_git))
        entry_yaml = yaml.safe_load(entry_path.read_text('UTF-8'))

        url = entry_yaml.get('url')
        if url is not None:
            url = url.strip().rstrip('/')

        comment = entry_yaml.get('comment')
        if comment is not None:
            comment = comment.rstrip()

        description = entry_yaml.get('description')
        if description is not None:
            description = description.rstrip()

        entry = SlopfreeEntry(
            name = entry_yaml['name'],
            category = entry_yaml['category'],
            url = url,
            description = description,
            ai_policy_url = entry_yaml['ai_policy_url'],
            comment = comment,
        )
        entries.append(entry)

    return entries

ALIASES = {
    'gnuimagemanipulationprogram': 'gimp',
    'gnomeloupe': 'loupe',
    'creativecommons': 'ccopensource',
    'elementaryos': 'elementary',
    'gentoolinux': 'gentoo',
    'löve2d': 'löve',
    'sciactiveinc': 'sciactive',
}

IGNORE_IN_NAME_PATTERN = re.compile(r'[-:_\s/]+')

def norm_name(name: str) -> str:
    name = IGNORE_IN_NAME_PATTERN.sub('', name).casefold()
    return ALIASES.get(name, name)

URL_PREFIX_PATTERN = re.compile(r'^https?://(?:www\.)?', re.I)

def norm_url(url: str) -> str:
    url = URL_PREFIX_PATTERN.sub('', url.strip())
    index = url.find('#')
    if index > 0:
        url = url[:index]
    return url

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--silent', action='store_true', default=False)
    ap.add_argument('--silent-not-found', action='store_true', default=False)
    ap.add_argument('--silent-project-url-missmatch', action='store_true', default=False)
    ap.add_argument('--silent-policy-url-missmatch', action='store_true', default=False)
    ap.add_argument('--silent-project-name-missmatch', action='store_true', default=False)

    args = ap.parse_args()

    print_not_found = not args.silent_not_found
    print_project_url_missmatch = not args.silent_project_url_missmatch
    print_policy_url_missmatch = not args.silent_policy_url_missmatch
    print_project_name_missmatch = not args.silent_project_name_missmatch

    if args.silent:
        print_not_found = False
        print_project_url_missmatch = False
        print_policy_url_missmatch = False
        print_project_name_missmatch = False

    policies = load_ai_contrib_policies()
    entries = load_slopfree_software_index()

    policies_by_url = {
        norm_url(policy.project_url): policy
        for policy in policies
    }

    policies_by_name = {
        norm_name(policy.project_name): policy
        for policy in policies
    }

    entries_by_url = {
        norm_url(entry.url): entry
        for entry in entries
        if entry.url is not None
    }

    entries_by_name = {
        norm_name(entry.name): entry
        for entry in entries
        if entry.url is not None
    }

    max_entry_name_len = max(len(entry.name) for entry in entries)
    max_project_name_len = max(len(policy.project_name) for policy in policies)
    max_entry_url_len = max(len(entry.url) if entry.url is not None else 4 for entry in entries)
    max_project_url_len = max(len(policy.project_url) for policy in policies)

    missing_in_index: list[AIContribPolicies] = []
    missing_in_policy_list: list[SlopfreeEntry] = []
    project_name_missmatch: list[tuple[SlopfreeEntry, AIContribPolicies]] = []
    project_url_missmatch: list[tuple[SlopfreeEntry, AIContribPolicies]] = []
    policy_url_missmatch: list[tuple[SlopfreeEntry, AIContribPolicies]] = []

    for policy in policies:
        if is_rather_false(policy.allows_ai):
            entry = entries_by_url.get(norm_url(policy.project_url))

            if entry is None:
                entry = entries_by_name.get(norm_name(policy.project_name))

            if entry is None:
                if print_not_found:
                    print(f'Project not in slopfree index: {policy.project_name:<{max_project_name_len}s} {policy.project_url:<{max_project_url_len}s} {policy.policy_url}', file=sys.stderr)
                missing_in_index.append(policy)

            else:
                if norm_name(entry.name) != norm_name(policy.project_name):
                    if print_project_name_missmatch:
                        print(f'Project name missmatch: {entry.name} != {policy.project_name}')
                    project_name_missmatch.append((entry, policy))

                if entry.url is None or norm_url(entry.url) != norm_url(policy.project_url):
                    if print_project_url_missmatch:
                        print(f'Project URL missmatch: {entry.name} {policy.project_url} != {entry.url}', file=sys.stderr)
                    project_url_missmatch.append((entry, policy))

                if norm_url(entry.ai_policy_url) != norm_url(policy.policy_url):
                    if print_policy_url_missmatch:
                        print(f'Policy URL missmatch: {entry.name} {policy.policy_url} != {entry.ai_policy_url}', file=sys.stderr)
                    policy_url_missmatch.append((entry, policy))

    for entry in entries:
        entry_url = entry.url
        policy = policies_by_url.get(norm_url(entry_url)) if entry_url is not None else None

        if policy is None:
            policy = policies_by_name.get(norm_name(entry.name))

        if policy is None:
            if print_not_found:
                print(f'Project not in AI policy list: {entry.name:<{max_entry_name_len}s} {entry.url:<{max_entry_url_len}s} {entry.ai_policy_url}', file=sys.stderr)
            missing_in_policy_list.append(entry)

    error_count = (
        len(missing_in_index) +
        len(missing_in_policy_list) +
        len(project_url_missmatch) +
        len(policy_url_missmatch) +
        len(project_name_missmatch)
    )

    print()
    print( 'Summary                                    Count    Missing')
    print(f'Slopfree Software Index entries:      {len(entries):10d} {len(missing_in_index):10d}')
    print(f'Open Source AI Contribution Policies: {len(policies):10d} {len(missing_in_policy_list):10d}')
    print(f'Project URL missmatches:  {len(project_url_missmatch):10d}')
    print(f'Policy URL missmatches:   {len(project_url_missmatch):10d}')
    print(f'Project name missmatches: {len(project_name_missmatch):10d}')
    print(f'Total error count:        {error_count:10d}')

    with open('README.md', 'wt') as fp:
        fp.write(
'''\
<!-- auto-generated file, do not change manually -->

Compare [Slopfree Software Index](https://codeberg.org/brib/slopfree-software-index)
and [Open Source AI Contribution Policies](https://github.com/melissawm/open-source-ai-contribution-policies).

'''
        )

        if missing_in_index:
            fp.write('## Projects missing in Slopfree Software Index\n\n')

            fp.write(' | '.join(EXPECTED_COLUMNS) + '\n')
            fp.write(' | '.join(['---'] * len(EXPECTED_COLUMNS)) + '\n')

            for policy in missing_in_index:
                fp.write(
                    f'[{policy.project_name}]({policy.project_url}) | '
                    f'[{policy.policy_name}]({policy.policy_url}) | '
                    f'{policy.allows_ai} | '
                    f'{str_optional_boolish(policy.disclosure_required)} | '
                    f'{str_optional_boolish(policy.copyright_statement)} | '
                    f'{str_optional_boolish(policy.human_in_the_loop)} | '
                    f'{policy.notes.replace('\n', '<br>') if policy.notes is not None else '-'}\n'
                )

            fp.write('\n')

        if missing_in_policy_list:
            fp.write('## Projects missing in Open Source AI Contribution Policy list\n\n')

            fp.write('Project | Policy link | Category | Description | Comment\n')
            fp.write('------- | ----------- | -------- | ----------- | -------\n')

            for entry in missing_in_policy_list:
                fp.write(
                    f'[{entry.name}]({entry.url}) | ' if entry.url is not None else
                    f'{entry.name} | '
                )
                fp.write(
                    f'<{entry.ai_policy_url}> | '
                    f'{entry.category} | '
                    f'{entry.description.replace('\n', '<br>') if entry.description is not None else '-'} | '
                    f'{entry.comment.replace('\n', '<br>') if entry.comment is not None else '-'}\n'
                )

            fp.write('\n')

        if project_name_missmatch:
            fp.write('## Missmatching Project Names\n\n')

            fp.write('Slopfree Software Index | Open Source AI Contribution Policies\n')
            fp.write('--- | ---\n')

            for entry, policy in project_name_missmatch:
                fp.write(
                    f'[{entry.name}]({entry.url}) | ' if entry.url is not None else
                    f'{entry.name} | '
                )
                fp.write(f'[{policy.project_name}]({policy.project_url})\n')

            fp.write('\n')

        if project_url_missmatch:
            fp.write('## Missmatching Project URLs\n\n')

            fp.write('Project | Slopfree Software Index | Open Source AI Contribution Policies\n')
            fp.write('--- | --- | ---\n')

            for entry, policy in project_url_missmatch:
                fp.write(f'{entry.name} | ')
                fp.write(f'<{entry.url}> | ' if entry.url is not None else '- | ')
                fp.write(f'<{policy.project_url}>\n')

            fp.write('\n')

        if policy_url_missmatch:
            fp.write('## Missmatching Policy URLs\n\n')

            fp.write('Project | Slopfree Software Index | Open Source AI Contribution Policies\n')
            fp.write('--- | --- | ---\n')

            for entry, policy in policy_url_missmatch:
                fp.write(f'{entry.name} | <{entry.ai_policy_url}> | <{policy.policy_url}>\n')

            fp.write('\n')

    if missing_in_policy_list:
        with open('open-source-ai-contribution-policies.md', 'wt') as fp:
            fp.write(
'''\
Auto-generated file of entries to submit to [Open Source AI Contribution Policies](https://github.com/melissawm/open-source-ai-contribution-policies).

## Policies

'''
            )
            fp.write(' | '.join(EXPECTED_COLUMNS) + '\n')
            fp.write(' | '.join(['---'] * len(EXPECTED_COLUMNS)) + '\n')

            for entry in missing_in_policy_list:
                fp.write(
                    f'[{entry.name}]({entry.url}) | ' if entry.url is not None else
                    f'{entry.name} | '
                )
                fp.write(
                    f'<{entry.ai_policy_url}> | No | - | - | - | '
                    f'{entry.comment.replace('\n', '<br>') if entry.comment is not None else '-'}\n'
                )

            fp.write('\n')
    else:
        try:
            os.remove('open-source-ai-contribution-policies.md')
        except FileNotFoundError:
            pass

    sys.exit(0 if error_count == 0 else 1)

if __name__ == '__main__':
    main()
