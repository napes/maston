import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from maston.index import Item, index_antt_library, index_package

RUST = """\
//! The crate.

/// Adds one.
/// Twice documented.
#[inline]
pub fn succ<const N: usize>(x: Wrap<{ N }>) -> usize
where
    usize: Copy,
    requires { x < 10 }
    ensures fits { result ≡ x + 1 -- a brace } in a comment
        × ({y : ℕ} → y ≡ y) }
{
    let _ = ('{', "}");
    x + 1
}

pub(crate) fn hidden() {}
fn private() {}

pub struct Nat {
    limbs: Vec<u64>,
}

pub struct Pair(pub u8, u8);

impl<'a> Nat {
    pub const LIMIT: Nat = Nat { limbs: Vec::new() };

    pub const fn from_u64(x: u64) -> Nat { Nat { limbs: vec![x] } }
}

impl<T: Fn() -> u8> Display for Wrapper<T> {
    fn fmt(&self) {}
}

pub trait Shape {
    fn area(&self) -> u64;
}

pub enum Sign { Plus, Minus }

mod inner {
    pub fn deep() {}
}

#[cfg(test)]
mod tests {
    pub fn helper() {}
}

#[test]
pub fn a_test() {}

#[cfg(not(test))]
pub fn shipped() {}

#[cfg(test)]
mod more;
"""

SPECS = """\
-- Copyright 2026 Someone
-- SPDX-License-Identifier: Apache-2.0

from std.Nat use ℕ

-- About the section before.
-- ---- Bits
-- The low bit.
pub low : ℕ → ℕ
low n = n % 2

pub replicate-snoc :
    (n : ℕ) {A : Type 0} (x : A)
    → replicate n x ++ (x ∷ []) ≡ x ∷ replicate n x
unfolding replicate
replicate-snoc zero x = refl
replicate-snoc (suc n) x = ap (x ∷_) (replicate-snoc n x)

-- Not low's.
helper : ℕ
helper = 0

mod _ {ℓ} {A : Type ℓ} where
  -- Appends.
  abbrev pub ◌++◌ : List A → List A → List A
  [] ++ ys = ys
  (x ∷ xs) ++ ys = x ∷ (xs ++ ys)

  pub data Tree : Type ℓ where
    leaf : Tree
    node : Tree → Tree → Tree

pub record Box {ℓ} (A : Type ℓ) : Type ℓ where
  pub get : A

axiom lem : (P : Type 0) → P ⊎ (¬ P)

pub ruleset rules = (auto,
  replicate-snoc)

mutual
  pub even : ℕ → Bool
  pub odd : ℕ → Bool
  even zero = true
  even (suc n) = odd n
  odd zero = false
  odd (suc n) = even n

unfoldable pub with_level {ℓ} : {A : Type ℓ} (a : A) → a ≡ a
with_level a = refl
"""


def write(root, path, text):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def by_name(items):
    return {i.name: i for i in items}


def test_rust(tmp_path):
    write(tmp_path, "src/lib.rt", RUST)
    write(tmp_path, "src/more.rt", "pub fn only_for_tests() {}\n")
    write(tmp_path, "src/a/mod.rt", "pub fn in_a() {}\n")
    write(tmp_path, "src/a/b.rt", "pub fn in_b();\n")
    items = by_name(index_package(tmp_path, "nat"))
    assert set(items) == {"succ", "Nat", "Pair", "Nat::from_u64", "Shape", "Sign", "deep",
                          "shipped", "in_a", "in_b"}
    succ = items["succ"]
    assert isinstance(succ, Item)
    assert (succ.kind, succ.module, succ.file, succ.line, succ.exported) == (
        "function", "nat", "src/lib.rt", 6, True)
    assert succ.statement == ("pub fn succ<const N: usize>(x: Wrap<{ N }>) -> usize "
                              "where usize: Copy,")
    assert succ.clauses == [["requires", "", "x < 10"],
                            ["ensures", "fits", "result ≡ x + 1 × ({y : ℕ} → y ≡ y)"]]
    assert succ.doc == "Adds one.\nTwice documented."
    assert succ.source.endswith("x + 1\n}")
    assert {"succ", "fits", "≡"} - set(succ.symbols) == {"fits"}
    assert len(succ.symbols) == len(set(succ.symbols))
    assert items["Nat"].kind == "type"
    assert items["Nat"].statement == "pub struct Nat"
    assert items["Nat"].source == "pub struct Nat {\n    limbs: Vec<u64>,\n}"
    assert items["Pair"].source == "pub struct Pair(pub u8, u8);"
    assert items["deep"].module == "nat::inner"
    assert items["in_a"].module == "nat::a"
    assert items["in_b"].module == "nat::a::b"


def test_antt(tmp_path):
    write(tmp_path, "specs/Lib.antt", SPECS)
    write(tmp_path, "specs/Lemmas.antt", "pub mod Lists\n")
    write(tmp_path, "lemmas/Lists.antt", "pub one : 0 < 1\none = tt\n")
    write(tmp_path, "proofs/Lib.antt", "pub mine : 0 ≡ 0\nmine = refl\n")
    found = index_package(tmp_path, "facts")
    items = by_name(found)
    assert len(items) == len(found)
    assert {n: i.kind for n, i in items.items()} == {
        "low": "definition", "replicate-snoc": "theorem", "◌++◌": "definition", "Tree": "type",
        "Box": "type", "lem": "axiom", "rules": "ruleset", "even": "definition",
        "odd": "definition", "with_level": "theorem", "one": "theorem", "mine": "theorem"}
    assert items["low"].doc == "The low bit."
    assert items["low"].module == "Rattle.facts.specs"
    assert items["low"].source == "pub low : ℕ → ℕ\nlow n = n % 2"
    snoc = items["replicate-snoc"]
    assert snoc.statement == ("(n : ℕ) {A : Type 0} (x : A) "
                              "→ replicate n x ++ (x ∷ []) ≡ x ∷ replicate n x")
    assert snoc.source.startswith("pub replicate-snoc :")
    assert "unfolding replicate" in snoc.source
    assert snoc.source.endswith("(replicate-snoc n x)")
    assert snoc.line == 12
    assert items["◌++◌"].doc == "Appends."
    assert items["◌++◌"].source.endswith("(xs ++ ys)")
    assert items["Tree"].source.endswith("node : Tree → Tree → Tree")
    assert items["Box"].statement == "{ℓ} (A : Type ℓ) : Type ℓ"
    assert items["rules"].statement == "auto, replicate-snoc"
    assert items["even"].source.endswith("even (suc n) = odd n")
    assert "even zero" not in items["odd"].source
    assert "odd (suc n) = even n" in items["odd"].source
    assert items["with_level"].statement == "{A : Type ℓ} (a : A) → a ≡ a"
    assert items["one"].module == "Rattle.facts.specs.Lemmas.Lists"
    assert items["mine"].module == "Rattle.facts.crate.proofs"
    assert not items["mine"].exported and items["one"].exported


def test_theorem_or_definition(tmp_path):
    theorems = [
        "a ≤ b", "(a b : ℕ) → a < b → b ≢ a", "{x : A} x ≡ x", "x ∈ xs", "P ↔ Q", "¬ (a ≡ b)", "⊥",
        "(k : ℕ) × (n ≡ 2 * k)", "(a ≡ b) × (c ≤ d)", "(a < b) ⊎ (b ≤ a)", "Σ ℕ (λ k. k ≡ n)",
        "let m = size l in m ≤ n", "ℕ → (x ≤ y)", "∥ (k : ℕ) × (k ≡ n) ∥₁", "x ≤± y",
        "x ≤ℝ y", "Q.◌<◌ p q", "PathP A a b",
    ]
    definitions = [
        "Bool", "ℕ", "List A", "Type 0", "A → A → Bool", "(a ≡ b) → ℕ", "(x : ℕ) × ℕ",
        "A ⊎ B", "a ≤ᵇ b", "dec→stable A", "IsProp A", "(n : ℕ) → Vec (n ≡ n)",
    ]
    types = theorems + definitions
    write(tmp_path, "T.antt", "".join(f"pub t{i} : {t}\n" for i, t in enumerate(types)))
    kinds = [i.kind for i in index_antt_library(tmp_path, "std")]
    assert dict(zip(types, kinds)) == {
        **dict.fromkeys(theorems, "theorem"), **dict.fromkeys(definitions, "definition")}


def test_library_modules(tmp_path):
    write(tmp_path, "List/Lib.antt", "pub a : ℕ\n")
    write(tmp_path, "List/Basic.antt", "pub b : ℕ\n")
    items = by_name(index_antt_library(tmp_path, "std"))
    assert items["a"].module == "std.List"
    assert items["b"].module == "std.List.Basic"
    assert items["b"].file == "List/Basic.antt"
