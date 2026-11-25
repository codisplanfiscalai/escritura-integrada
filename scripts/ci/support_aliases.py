"""Publica latest nos pacotes de suporte que passaram pelo smoke da release."""
import json
import os

from scripts.image_tools import SERVICE_IMAGE_NAMES, read_json, validate_manifest, write_json
from .github_api import GitHub
from .image_aliases import REPOSITORY, Registry, verify_alias_visibility
from .release import guard, head, validate_plan


def promote(gh, plan, manifest, credential, actor, registry_factory=Registry):
    validate_plan(plan, REPOSITORY)
    validate_manifest(manifest)
    if (any(plan[key] != manifest[key] for key in ('channel', 'version', 'source_sha'))
            or manifest.get('smoke', {}).get('status') != 'passed'):
        raise ValueError('A promoção exige o manifesto publicado e testado da mesma release.')

    def check_head():
        if head(gh, plan['branch']) != plan['source_sha']:
            raise RuntimeError('Branch de origem avançou durante a promoção das imagens de suporte.')

    candidates = {}
    for name in SERVICE_IMAGE_NAMES:
        image = manifest['images'][name]
        registry = registry_factory(name)
        registry.authenticate(actor=actor, credential=credential)
        source = registry.manifest(image['tag'])
        if source['digest'] != image['digest'] or json.loads(source['raw'])['config']['digest'] != image['image_id']:
            raise RuntimeError('A imagem de suporte diverge da publicação verificada: ' + name)
        previous = registry.manifest('latest', missing=True)
        candidates[name] = (registry, source, previous['digest'] if previous else None)

    guard(gh, plan)
    promoted = {}
    for name, (registry, source, previous) in candidates.items():
        check_head()
        digest = source['digest']
        if previous != digest:
            registry.put_alias('latest', source)
            verify_alias_visibility(registry, 'latest', digest, check_head, allow_missing=True)
        promoted[name] = {'digest': digest, 'previous_digest': previous, 'changed': previous != digest}
    return {'source_sha': plan['source_sha'], 'images': promoted}


def main():
    plan = read_json('build/ci-plan.json')
    manifest = read_json('artifacts/images-published.json')
    branch = plan['branch']
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('GITHUB_JOB') != 'publish'
            or os.environ.get('GITHUB_WORKFLOW_REF') != f'{REPOSITORY}/.github/workflows/release.yml@refs/heads/{branch}'):
        raise RuntimeError('Os aliases de suporte são publicados somente pelo job de release autorizado.')
    report = promote(GitHub(), plan, manifest, os.environ['GH_TOKEN'], os.environ['GITHUB_ACTOR'])
    write_json('artifacts/support-aliases.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
