# GreaterWMS – version corrigée et étendue

**WMS open source remis en état : comptabilité des stocks fiable, FIFO/FEFO, accès cloisonnés et 53 tests de régression.**

> Ce dépôt est une version modifiée du projet open source [GreaterWMS](https://github.com/GreaterWMS/GreaterWMS) (v2.1.48, licence Apache 2.0). L'application d'origine n'est pas de moi. Mon travail : la déployer, simuler des flux d'entrepôt, documenter les anomalies et piloter leur correction. Le code des corrections et les tests ont été écrits avec l'aide d'IA (Claude et Gemini).

**Stack** : Django 4.1 · Django REST Framework · SQLite · Vue 2 / Quasar 1 (web) · Vue 3 / Quasar 2 (PDA)

## Lire les changements

| Étape | Contenu |
| --- | --- |
| Commit 1 | Code d'origine, sans modification |
| Commit 2 | 17 anomalies corrigées, 27 tests |
| Commit 3 | Jetons de session, rôles, lots et dates d'expiration, transactions, langues ; 53 tests au total |

Comparer le premier commit avec `main` montre exactement ce qui a changé.

## Trois exemples

**FIFO faussé après un transfert.** Le prélèvement triait les lignes par identifiant. Déplacer une palette créait une nouvelle ligne, donc un nouvel identifiant : la marchandise la plus ancienne passait en dernier. Le tri utilise maintenant la date d'expiration, puis la date d'entrée.

**Reliquats écrasés.** Avec 10 pièces déjà en reliquat et 5 de plus, le total affichait 5 au lieu de 15. Le calcul est maintenant cumulatif, et les tests vérifient l'équilibre du stock :
`en stock = commandable + commandé + à prélever + contrôle + bloqué + endommagé`.

**Commandes d'autres clients visibles.** Le portail client filtrait seulement dans le navigateur. Le filtre est maintenant appliqué par le serveur.

## Principales corrections

| Domaine | Corrections | Fiches |
| --- | --- | --- |
| Stock et sorties | FIFO, reliquats, prélèvement partiel, numéros de commande en double, écritures annulées en cas d'erreur | 001, 004, 010, 011, 016, 017, 022, 025 |
| Entrées et emplacements | traçabilité des transferts, emplacements vides, nettoyage des brouillons | 014, 015, 021 |
| Inventaire | doubles comptages, écarts erronés, mélange entre entrepôts | 012, 013, 026 |
| Sécurité | jetons de session de 24 h, rôles, cloisonnement des données, WebSocket | 002, 003, 009, 018, 019, 020 |
| Interface | faux messages de succès, connexion après renommage, 11 langues | 005, 006, 007, 008, 024, 027 |
| Nouveauté | numéros de lot et dates d'expiration (FEFO) | 023 |

Les fiches détaillées (problème, cause, décision, solution, vérification) sont dans [docs/issues](docs/issues/README.md), en chinois.

## Démarrage

Prérequis : Python 3.10. Le site web est déjà compilé, Node.js n'est pas nécessaire.

```sh
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8008
```

Ouvrir `http://127.0.0.1:8008/` et créer un compte : des données de démonstration sont ajoutées automatiquement. Le port 8008 est obligatoire, le site web l'utilise pour appeler l'API.

## Tests

```sh
python manage.py test regression_tests
```

Les tests utilisent une base temporaire. Ils passent par l'API : réception, rangement, commande, prélèvement, expédition, inventaire, droits d'accès.

## Limites connues

- SQLite ne verrouille pas les lignes : pour plusieurs utilisateurs simultanés, il faut PostgreSQL ou MySQL. Aucun test de charge n'a été fait.
- L'application PDA a été testée dans un navigateur, pas sur un appareil réel ; elle doit être recompilée depuis `app/`.
- Les traductions ajoutées n'ont pas été relues par des locuteurs natifs.
- Réglages de développement (`DEBUG = True`) : ne pas exposer tel quel sur Internet.

## Licence

[Apache 2.0](LICENSE), comme le projet d'origine. README d'origine : [English](README.en.md) · [中文](README_CN.md).

---

**English** – A corrected and extended version of the open source GreaterWMS 2.1.48. I deployed it, simulated warehouse flows, documented the defects and directed the fixes, written with AI assistance (Claude, Gemini). The first commit is the untouched upstream code, so the diff shows every change.

**中文** – 开源仓库系统 GreaterWMS 2.1.48 的修正扩展版。我负责部署、模拟业务、记录问题和主导修正，代码在 AI（Claude、Gemini）辅助下完成。第一个提交是未改动的上游源码。
