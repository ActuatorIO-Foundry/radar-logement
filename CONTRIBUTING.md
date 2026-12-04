# Contribuer à Radar Logement

Le projet utilise Python 3.10 ou plus récent, SQLite et du JavaScript exécuté directement dans le navigateur. Les tâches courantes se lancent depuis la racine du dépôt. Python suffit pour démarrer l’application.

## Développer sur un profil de test

Pour isoler vos essais sous macOS ou Linux, indiquez un dossier de données temporaire et un port disponible.

```sh
export RADAR_DATA_DIR="$(mktemp -d)"
python3 server.py --port 8790 --open
```

Sous Windows PowerShell, utilisez un nouveau dossier du répertoire temporaire.

```powershell
$env:RADAR_DATA_DIR = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
py -3 server.py --port 8790 --open
```

Exécutez la suite depuis un autre terminal. Les tests utilisent des répertoires isolés. Les tests HTTP démarrent un service sur la boucle locale.

```sh
python3 -m unittest discover -s tests -v
```

Sous Windows, remplacez `python3` par `py -3`. Les commandes du test navigateur se trouvent dans le [workflow CI](.github/workflows/tests.yml).

## Proposer une modification

1. Partez de la branche visée par la contribution. Pour la refonte en cours, utilisez `Refactor`. Créez `feature/nom` ou `bugfix/nom` et faites un changement qui se vérifie indépendamment.
2. Pour une régression, ajoutez un cas qui échoue avant le correctif. Pour une source, fournissez une page synthétique et le diagnostic attendu. Pour une migration, chargez une copie SQLite créée par la version précédente et ouvrez-la deux fois.
3. Utilisez des commits sémantiques, par exemple `fix(collecte): conserver les catalogues en attente après un arrêt`. Dans la proposition de changement, décrivez le parcours concerné, les tests exécutés et les limites observées.
4. Partagez uniquement des fixtures synthétiques. Un rapport utile tient souvent en un nom d’éditeur, une version de Radar, un motif du journal et des étapes de reproduction. Gardez profils, fiches personnelles, notes, cookies et jetons sur votre machine.

## Repères dans le dépôt

| Besoin | Point d’entrée |
|---|---|
| Comprendre les compromis de la refonte | [Audit et plan](docs/refonte.md) |
| Brancher un éditeur | [Guide des adaptateurs](docs/adaptateurs.md) |
| Interpréter une règle métier | `radar/preferences.py`, `radar/lease.py` et leurs tests |
| Maintenir le référentiel géographique | [Notice des données](radar/data/README.md) |
| Vérifier les parcours HTTP et navigateur | `tests/test_service.py` et [workflow CI](.github/workflows/tests.yml) |

Le code des contributions est distribué sous [licence MIT](LICENSE). Indiquez la provenance et la licence de toute donnée ou image proposée.
