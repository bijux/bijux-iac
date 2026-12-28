"""Validate source-declared native foundation ownership with retained history only."""
from scripts.inventory.authority import GITHUB_IDENTITIES,GITLAB_PROJECTS,PERSONAL_MIRRORS,validate_identity

OFF={'enabled':False,'writer':None,'branches':[],'tags':[]}


def native(name,value,transition):
    """Source consistency only; provider effect and operator consent are separate."""
    from scripts.inventory.foundation_transition import require_view
    view=require_view(transition);row=view.row(name)
    if row['activated']['profile']!='github-owned' or row['activated']['generation']<=0:
        raise ValueError('Native source authority requires the positively activated transition declaration')
    if row['desired'] not in {'github-owned','frozen','github-validation'}:
        raise ValueError('Native source authority cannot resurrect a legacy desired writer')
    for key in ('current','target'):
        validate_identity(name+' '+key,value[key],host='github.com',path='bijux/'+name,
                          identifier=GITHUB_IDENTITIES[name],provider='github-actions')
    if value['status']!='active' or value['mirror_publication']!=OFF or value['mirror_publication'].get('enabled') is not False:
        raise ValueError('Native foundation synchronization must be completely disabled in both directions')
    expected=[{'host':'gitlab.com','path':prefix+name,'id':number,'execution_enabled':False}
              for prefix,number in [('bijux-oss/',GITLAB_PROJECTS[name]),('bijux/',PERSONAL_MIRRORS[name])]]
    if (value['mirrors']!=expected or any(type(row.get('id')) is not int or row.get('execution_enabled') is not False
                                        for row in value['mirrors'])):
        raise ValueError('Both exact nonexecuting GitLab historical identities must survive native ownership')
