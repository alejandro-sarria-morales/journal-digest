-- Copy Alejandro's 11 journals into his account.
-- 1. Sign in on the website once (this creates your account).
-- 2. Replace the email below with the one you signed in with, then run this in the Supabase SQL editor.
with me as (select id from auth.users where email = 'YOUR-EMAIL@duke.edu')
-- Left uninitialized on purpose: the first email covers the past week, later ones only what is new.
insert into public.follows (user_id, kind, openalex_id, display_name, detail)
select me.id, 'source', v.oid, v.name, v.issn
from me, (values
  ('S157620343',  'American Sociological Review',            'ISSN 0003-1224'),
  ('S122471516',  'American Journal of Sociology',           'ISSN 0002-9602'),
  ('S98355519',   'Poetics',                                 'ISSN 0304-422X'),
  ('S181883320',  'Sociological Methodology',                'ISSN 0081-1750'),
  ('S9536269',    'Sociological Methods & Research',         'ISSN 0049-1241'),
  ('S2764360065', 'American Journal of Cultural Sociology',  'ISSN 2049-7113'),
  ('S29331042',   'Political Analysis',                      'ISSN 1047-1987'),
  ('S4210196583', 'Journal of Computational Social Science', 'ISSN 2432-2725'),
  ('S59628311',   'Behavioral and Brain Sciences',           'ISSN 0140-525X'),
  ('S2739021930', 'Sociological Science',                    'ISSN 2330-6696'),
  ('S61274580',   'Annual Review of Sociology',              'ISSN 0360-0572')
) as v(oid, name, issn)
on conflict (user_id, kind, openalex_id) do nothing;
