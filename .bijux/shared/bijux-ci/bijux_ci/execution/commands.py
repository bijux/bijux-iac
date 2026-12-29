"""Select exact owned operation commands without provider administration."""
from __future__ import annotations
from ..contracts.discovery import require
from ..contracts.partitioning import configured_partitions


def operation_commands(root, contract, *, artifact_root, node_executable, catalogue_python=None, provider_commands=None):
    operation, args = contract['operation'], contract['args']
    python = ['python3','-B']
    docs = 'tests/bijux-docs/'
    execution = docs + 'execution/'
    renderer_python = 'artifacts/bijux-docs/python/bin/python'
    if operation == 'plan':
        return [python + [execution + 'input_planning/cli.py','plan']]
    if operation in {'standard','policy'}:
        selected=(provider_commands or {}).get(operation)
        require(isinstance(selected,list) and selected,'Provider policy commands are unavailable')
        return selected
    if operation == 'contracts':
        partition_count=configured_partitions()
        require(isinstance(args, list) and len(args) == 1 and type(args[0]) is int
                and 0 <= args[0] < partition_count,
                'Contract operation requires its source-owned partition index')
        require(isinstance(artifact_root,str) and artifact_root.startswith('artifacts/')
                and not any(part in {'','.','..'} for part in artifact_root.split('/')),
                'Contract artifacts require a bounded native owner path')
        return [['make', 'contract-tests' if args[0] == 0 else 'contract-unit-tests',
                 'CONTRACT_UNIT_PARTITION=' + str(args[0]),
                 'CONTRACT_UNIT_PARTITION_COUNT=' + str(partition_count),
                 'CONTRACT_ARTIFACT_ROOT=' + artifact_root]]
    if operation == 'catalogue':
        require(catalogue_python is not None, 'Catalogue commands require the owned CPython recipe')
        base = 'UI_CATALOGUE_BASE_PYTHON=' + str(catalogue_python)
        commands = [['make','ui-test-install-catalogue',base]]
        if args == ['tracked-entrypoint']:
            commands.append(['make','ui-test-install-catalogue-default',base])
        return commands + [['make','ui-test-catalogue','UI_CATALOGUE_GROUP=' + args[0]]]
    if operation == 'commands':
        return [['make','ui-test-install-docs'], python + [execution + 'publication_gate.py','run',
                '--python',renderer_python,'--output','artifacts/bijux-docs/publication-commands']]
    if operation == 'renderer':
        return [['make','ui-test-install','ui-test-install-docs'], python + [execution + 'renderer_controls.py',
                'run','--python',renderer_python,'--node',str(node_executable),
                '--group',args[0],'--output','artifacts/bijux-docs/renderer-controls/' + args[0]]]
    if operation == 'fixtures':
        return [['make','ui-test-install','ui-test-install-docs','ui-test-fixtures'],
                [renderer_python,'-B','shared/bijux-docs/tooling/security/renderer_fingerprints.py',
                 '--output','artifacts/bijux-docs/renderer-source-observation.json'],
                [renderer_python,'-B',docs + 'generated/build.py','--output','artifacts/bijux-docs/contrast-generated',
                 '--base-url','http://127.0.0.1:62599'], python + [execution + 'browser_gate.py','prepare']]
    if operation == 'browser':
        return [python + [execution + 'browser_gate.py','run','--batch',args[0],'--engine',args[1]]]
    if operation == 'persisted':
        return [python + [execution + 'persisted_reader.py','run']]
    if operation == 'browser-faults':
        return [python + [execution + 'frontend_faults.py','browser','--engine',args[0]]]
    if operation == 'public-faults':
        return [['make','ui-test-install-docs'], python + [execution + 'frontend_faults.py',
                'public','--python',renderer_python]]
    if operation == 'diagram-dependency':
        return [['make','ui-test-install'],
                ['make','-f','shared/bijux-docs/tooling/diagrams/Makefile',
                 'diagrams-install','diagrams-build'],
                ['node','shared/bijux-docs/tooling/diagrams/qualify.mjs',
                 '--bundle','artifacts/website-security/dependencies/renderer/mermaid-11.17.2.min.js',
                 '--playwright','artifacts/bijux-docs/node-runtime',
                 '--output','artifacts/website-security/dependencies/browser-corpus.json'],
                python + ['shared/bijux-docs/tooling/diagrams/verify_qualified.py']]
    if operation in {'navigation','report'}:
        return [python + [execution + 'frontend_faults.py','aggregate'],
                python + [execution + 'browser_gate.py','aggregate'],
                python + [execution + 'renderer_controls.py','verify','--output','artifacts/bijux-docs/renderer-controls'],
                python + [execution + 'input_planning/cli.py','verify']] + (
                    [['bash','shared/bijux-checks/scripts/run-bijux-check-suite.sh',
                      '--consumer','.bijux/checks.consumer.json','--artifacts-dir','artifacts/bijux-checks']]
                    if operation == 'report' else [])
    raise ValueError('Unsupported CI operation: ' + str(operation))
