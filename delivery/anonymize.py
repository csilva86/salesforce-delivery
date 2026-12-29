"""Anonymise text before any model sees it (G2), and restore it on the way back.

What is replaced, in this order:
  1. patterns: URLs, e-mails, CPF, CNPJ and phone numbers (any CPF/CNPJ-shaped
     number, valid check digits or not);
  2. the client's terms, from privado/termos.txt (people, companies, products,
     places), matched without regard to case or accents. A person's first and
     last names are also matched on their own when written with a capital.

The same original always gets the same placeholder ([PESSOA_1], [EMAIL_2]...).
The map placeholder -> original goes to privado/mapa.json and never leaves it.

Names have no fixed shape, so step 2 is only as good as the list. `candidates`
lists what still looks like a name (capitalised or all-caps words that are not
common vocabulary, long numbers) for the consultant to review before the
anonymisation is approved.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

CATEGORIES = {"pessoa": "PESSOA", "empresa": "EMPRESA", "produto": "PRODUTO", "local": "LOCAL", "outro": "TERMO"}
PLACEHOLDER = re.compile(r"\[(PESSOA|EMPRESA|PRODUTO|LOCAL|TERMO|EMAIL|URL|CPF|CNPJ|TELEFONE|NUMERO)_\d+\]")

PATTERNS = [
    ("URL", re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"')\]]+")),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")),
    ("CNPJ", re.compile(r"(?<![\d.])\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?![\d])")),
    ("CPF", re.compile(r"(?<![\d.])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d])")),
    ("TELEFONE", re.compile(r"(?<![\d])(?:\+?55\s?)?(?:\(\d{2}\)\s?|\d{2}[\s-])9?\d{4}[\s-]?\d{4}(?![\d])")),
    # A bare domain (pinheiroalto.com.br) names the client as surely as an e-mail. File names are kept.
    ("URL", re.compile(r"(?i)(?<![\w@.\[])(?:[a-z0-9][a-z0-9-]*\.)+(?!(?:json|ya?ml|md|txt|csv|pdf|docx?|xlsx?|"
                       r"pptx?|py|js|ts|html?|xml|cls|trigger|png|jpe?g|zip)\b)[a-z]{2,10}(?![\w.-]*\w)")),
]

# Public domains that say nothing about the client.
PUBLIC_DOMAINS = re.compile(r"(?i)^(?:[\w-]+\.)*(salesforce\.com|force\.com|salesforce-setup\.com|trailhead\.com|"
                            r"anthropic\.com|example\.(?:com|org|net))$")

# Extra patterns for OCR text, where characters are misread: "@" read as "O" or "©" (before the
# patterns above), digits read as letters (after them).
OCR_BEFORE = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]{2,}\s?[@©®]\s?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
                         r"|[A-Za-z0-9._%+-]{2,}\s[O0Q]\s[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")),
]
OCR_AFTER = [
    ("NUMERO", re.compile(r"(?<![\w\[])(?=(?:[^\s]*\d){6})[\dOoIlSBgqZz][\dOoIlSBgqZz.\-/]{7,20}"
                          r"[\dOoIlSBgqZz](?![\w\]])")),
]

ACCENTS = {"a": "aàáâãä", "e": "eèéêë", "i": "iìíîï", "o": "oòóôõö", "u": "uùúûü", "c": "cç", "n": "nñ"}
NAME_PARTICLES = {"da", "de", "do", "das", "dos", "e", "di", "del", "van", "von", "la", "le", "y"}

# Words that are not names even with a capital: sentence starts, requirement and Salesforce vocabulary.
COMMON = set("""
a ao aos as à às o os um uma uns umas e é ou de da do das dos em no na nos nas num numa por pelo pela pelos
pelas para com sem sob sobre entre até após antes depois como quando onde que qual quais quem cujo se não sim
mais menos muito muita muitos muitas todo toda todos todas cada outro outra outros outras mesmo mesma esse essa
este esta isso isto aquele aquela ele ela eles elas nós você vocês seu sua seus suas nosso nossa já também só
apenas ainda então porém mas pois caso deve devem pode podem será serão ser estar está estão foi tem têm ter
haver há fazer faz criar cria editar edita ver vê listar consultar enviar envia receber recebe registrar
o sistema usuário usuários cliente clientes colaborador colaboradores equipe área gestor gestora gerente
coordenador coordenadora diretor diretora analista vendedor vendedores time empresa empresas projeto projetos
requisito requisitos regra regras processo processos documento contexto objetivo objetivos escopo premissa
premissas restrição restrições acesso acessos perfil perfis permissão permissões relatório relatórios painel
painéis campo campos objeto objetos registro registros tela telas fluxo fluxos aprovação aprovações
integração integrações dados dado lista status data datas prazo prazos valor valores total quantidade
dia dias semana semanas mês meses ano anos hoje amanhã ontem hora horas minuto minutos
janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro
segunda terça quarta quinta sexta sábado domingo
salesforce sales service cloud experience commerce marketing platform plataforma flow flows apex lwc aura
visualforce agentforce einstein lightning trigger triggers report reports dashboard dashboards account
accounts contact contacts lead leads opportunity opportunities case cases task tasks user users profile
permission set sets org orgs sandbox production api rest soap json csv pdf docx xlsx excel word email e-mail
crm erp sap sla kpi id ids url sms whatsapp portal app mobile web
seção página tabela anexo item itens cpf cnpj rg reunião ata nota observação versão revisão alto alta médio média baixo baixa
obrigatório opcional empréstimo empréstimos aviso avisos biblioteca contato contatos fornecedor fornecedores
limite limites responsável responsáveis resumo prioridade dono dona solicitante financeiro financeira exemplo
fictício fictícia ti rh jurídico comercial compras vendas suporte atendimento marketing operações logística
estoque produto produtos pedido pedidos contrato contratos fatura faturas faturamento pagamento pagamentos
cadastro cadastros caso conta contas oportunidade oportunidades tarefa tarefas evento eventos mensagem
mensagens notificação notificações alerta alertas regra critério critérios descrição nome nomes tipo tipos
categoria categorias origem destino entrada saída sede filial matriz unidade unidades departamento setor
requisito funcional funcionais técnico técnica técnicos técnicas negócio negócios id sim não n/a
must should could won't nice have
the of and to in is that for it with as be must should each when system user customer are an or not on by
this at from all can will may new one two three yes no
""".split())

COMMON_FOLDED: set[str] = set()  # filled below, once fold() exists

LONG_NUMBER = re.compile(r"(?<![\w\[])\d[\d.\-/]{7,}\d(?![\w\]])")
CAPITALISED = re.compile(r"(?<![\w\[])([A-ZÀ-Ý][A-Za-zÀ-ÿ0-9'’-]{2,}|[A-Z]{2,}[0-9]*)(?![\w\]])")


class TermsError(Exception):
    pass


def fold(text: str) -> str:
    """Case- and accent-insensitive key."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).casefold().strip()


COMMON_FOLDED.update(fold(w) for w in COMMON)


def char_class(ch: str, upper_only: bool = False) -> str:
    base = fold(ch)
    if base in ACCENTS:
        variants = ACCENTS[base].upper() if upper_only else ACCENTS[base] + ACCENTS[base].upper()
        return "[" + variants + "]"
    if ch.isalpha():
        return "[" + re.escape(ch.upper()) + ("" if upper_only else re.escape(ch.lower())) + "]"
    return re.escape(ch)


def term_regex(term: str, capital_first: bool = False) -> re.Pattern:
    """Whole-word match, any case and any accents; with capital_first, the first letter must be upper case."""
    words = []
    for w, word in enumerate(term.split()):
        words.append("".join(char_class(ch, upper_only=capital_first and w == 0 and i == 0)
                             for i, ch in enumerate(word)))
    return re.compile(r"(?<![\w\[])" + r"\s+".join(words) + r"(?![\w\]])")


def parse_terms(text: str) -> list[tuple[str, str]]:
    """`categoria: termo` per line; # starts a comment."""
    out, seen = [], set()
    for n, line in enumerate(text.splitlines(), start=1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise TermsError(f"termos.txt line {n}: use `categoria: termo` ({', '.join(CATEGORIES)}).")
        cat, term = (x.strip() for x in line.split(":", 1))
        cat = fold(cat)
        if cat not in CATEGORIES:
            raise TermsError(f"termos.txt line {n}: unknown category '{cat}' ({', '.join(CATEGORIES)}).")
        if len(term) < 2:
            raise TermsError(f"termos.txt line {n}: term too short.")
        key = (cat, fold(term))
        if key not in seen:
            seen.add(key)
            out.append((cat, term))
    return out


@dataclass
class Anonymizer:
    terms: list[tuple[str, str]] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)  # placeholder -> original
    _keys: dict[tuple[str, str], str] = field(default_factory=dict)  # (kind, folded) -> placeholder
    _counts: Counter = field(default_factory=Counter)

    def __post_init__(self):
        rules: list[tuple[int, str, str, re.Pattern]] = []
        for cat, term in self.terms:
            kind = CATEGORIES[cat]
            rules.append((len(term), kind, term, term_regex(term)))
            if cat == "pessoa":
                for part in term.split():
                    if len(part) >= 3 and fold(part) not in NAME_PARTICLES and fold(part) not in COMMON_FOLDED:
                        rules.append((len(part), kind, term, term_regex(part, capital_first=True)))
        self._term_rules = sorted(rules, key=lambda r: -r[0])  # longest first
        # OCR: a person's parts match in any case ("mariana.teixeira" from a misread e-mail).
        ocr_rules: list[tuple[int, str, str, re.Pattern]] = []
        for cat, term in self.terms:
            kind = CATEGORIES[cat]
            ocr_rules.append((len(term), kind, term, term_regex(term)))
            for part in term.split():
                if len(part) >= 3 and fold(part) not in NAME_PARTICLES and fold(part) not in COMMON_FOLDED:
                    ocr_rules.append((len(part), kind, term, term_regex(part)))
        self._ocr_rules = sorted(ocr_rules, key=lambda r: -r[0])
        self._fuzzy_parts = [(fold(part), CATEGORIES[cat], term) for cat, term in self.terms for part in term.split()
                             if len(part) >= FUZZY_MIN and fold(part) not in COMMON_FOLDED]

    def placeholder(self, kind: str, original: str, key_text: str | None = None) -> str:
        key = (kind, fold(key_text if key_text is not None else original))
        if key not in self._keys:
            self._counts[kind] += 1
            ph = f"[{kind}_{self._counts[kind]}]"
            self._keys[key] = ph
            self.mapping[ph] = key_text if key_text is not None else original
        return self._keys[key]

    def anonymize(self, text: str, ocr: bool = False) -> str:
        """With ocr=True (text read by OCR): misread e-mails and numbers are caught, a person's names
        match in any case, and a word one or two letters off a client term is replaced too."""
        # Sentinels keep a replaced span from being matched again by a later rule.
        held: list[str] = []

        def hold(ph: str) -> str:
            held.append(ph)
            return f"\ue000{len(held) - 1}\ue001"

        def replace(m: re.Match, kind: str) -> str:
            if kind == "URL" and PUBLIC_DOMAINS.match(m.group(0)):
                return m.group(0)
            return hold(self.placeholder(kind, m.group(0)))

        for kind, rx in (OCR_BEFORE + PATTERNS + OCR_AFTER if ocr else PATTERNS):
            text = rx.sub(lambda m, k=kind: replace(m, k), text)
        for _, kind, term, rx in (self._ocr_rules if ocr else self._term_rules):
            text = rx.sub(lambda m, k=kind, t=term: hold(self.placeholder(k, t, key_text=t)), text)
        if ocr:
            text = WORD.sub(lambda m: self._fuzzy(m.group(0), hold), text)
        return re.sub("\ue000(\\d+)\ue001", lambda m: held[int(m.group(1))], text)

    def _fuzzy(self, word: str, hold) -> str:
        key = fold(word)
        if len(key) < FUZZY_MIN or key in COMMON_FOLDED:
            return word
        for part, kind, term in self._fuzzy_parts:
            if abs(len(part) - len(key)) <= 2 and distance(part, key) <= (1 if len(part) < 9 else 2):
                return hold(self.placeholder(kind, term, key_text=term))
        return word


WORD = re.compile(r"(?<![\w\[\ue000])[A-Za-zÀ-ÿ0-9]+(?![\w\]\ue001])")
FUZZY_MIN = 5


def distance(a: str, b: str) -> int:
    """Levenshtein distance, small strings only."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def restore(text: str, mapping: dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: mapping.get(m.group(0), m.group(0)), text)


def candidates(texts: list[str], ignore: set[str] = frozenset()) -> list[tuple[str, int]]:
    """What still looks like a name or an identifier after anonymisation, most frequent first."""
    found: Counter = Counter()
    ignore_folded = {fold(w) for w in ignore}
    for text in texts:
        clean = PLACEHOLDER.sub(" ", text)
        for m in CAPITALISED.finditer(clean):
            word = m.group(1).strip("'’-")
            if fold(word) in COMMON_FOLDED or fold(word) in ignore_folded or len(word) < 2:
                continue
            found[word] += 1
        for m in LONG_NUMBER.finditer(clean):
            if m.group(0) not in ignore:
                found[m.group(0)] += 1
    return sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
