# Référentiel local des communes

`communes.json.gz` rassemble les **34 969 entrées communales** du découpage administratif français et les **45 arrondissements municipaux** de Paris, Lyon et Marseille. L’extraction du **1er décembre 2026** couvre la métropole et les territoires ultramarins présents dans l’API Géo. Les codes communaux ont été comparés au millésime **2026** du paquet officiel `@etalab/decoupage-administratif@6.1.0`. L’API inclut aussi des subdivisions territoriales ultramarines. Cinq entrées n’ont aucun code postal.

Les noms, codes INSEE, départements ou territoires, codes postaux, populations et centres géographiques proviennent de l’API Découpage administratif. La population sert à trier les suggestions homonymes. Le rayon est la distance à vol d’oiseau entre les centres publiés. Deux communes dont les limites se touchent peuvent avoir des centres éloignés. Les arrondissements municipaux sont sélectionnables individuellement.

## Attribution et réutilisation

Le fichier de données compilé est distribué sous **Open Database License 1.0**. Il est disponible sous forme lisible par machine dans ce répertoire. La licence MIT du logiciel couvre le code. [Licence ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)

- **Découpage administratif**, data.gouv.fr et contributeurs, millésime 2026. Codes administratifs INSEE, codes postaux La Poste et populations de référence. Données sous Licence Ouverte 2.0. [Jeu de données](https://www.data.gouv.fr/datasets/decoupage-administratif-1) · [Licence Ouverte](https://www.etalab.gouv.fr/licence-ouverte-open-licence/)
- **Contours administratifs**, data.gouv.fr et contributeurs, millésime 2026. Les centres de l’API sont issus de ces géométries, notamment de l’IGN, d’OpenStreetMap et de ses contributeurs, de la Polynésie française et de la Nouvelle-Calédonie. Le producteur diffuse le jeu sous ODbL. [Jeu de données et sources détaillées](https://www.data.gouv.fr/datasets/contours-administratifs) · [Contributeurs OpenStreetMap](https://www.openstreetmap.org/copyright)
- **API Découpage administratif**, data.gouv.fr. [Service](https://geo.api.gouv.fr/decoupage-administratif) · [Fabrication des données](https://github.com/datagouv/api-geo/blob/master/download-sources.sh)

## Actualiser les données

Depuis ce répertoire, téléchargez les deux réponses officielles puis reconstruisez le fichier. Les appels réseau interviennent uniquement lors de cette actualisation.

```sh
curl -fSs 'https://geo.api.gouv.fr/communes?fields=nom,code,codeDepartement,codesPostaux,centre,population&format=json' -o /tmp/radar-communes.json
curl -fSs 'https://geo.api.gouv.fr/communes?type=arrondissement-municipal&fields=nom,code,codeDepartement,codesPostaux,centre,population,codeParent,type&format=json' -o /tmp/radar-arrondissements.json
python3 build_localities.py /tmp/radar-communes.json /tmp/radar-arrondissements.json
```

Actualisez la date, le millésime et les effectifs de cette notice lors d’une nouvelle extraction.
