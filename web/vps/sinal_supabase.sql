-- Sinal de vida do Supabase: rode UMA vez no SQL Editor do projeto MergeDesk (supabase.com > projeto > SQL Editor > New query).
-- Cria uma tabela com uma linha só (a hora do último sinal) e a função que o servidor chama todo dia.
-- Ninguém lê nem altera a tabela direto: só a função mexe nela.
create table if not exists public.sinal_de_vida (id int primary key, visto_em timestamptz not null);
alter table public.sinal_de_vida enable row level security;
revoke all on public.sinal_de_vida from anon, authenticated;

create or replace function public.sinal_de_vida() returns timestamptz
language sql security definer set search_path = public as $$
  insert into public.sinal_de_vida (id, visto_em) values (1, now())
  on conflict (id) do update set visto_em = excluded.visto_em
  returning visto_em;
$$;
revoke all on function public.sinal_de_vida() from public;
grant execute on function public.sinal_de_vida() to anon;
