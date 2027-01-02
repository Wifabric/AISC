# Provider regression · quick · PASS

engine | version | mode | case | base | login | expected | actual | requests | count | turn | control | official | auth | session | ms | status | error
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
claude | 2.1.346 | direct | healthy | True | logged-in | b | b:200 | [[1, 'aux', 'b', 200], [1, 'main', 'b', 200], [1, 'aux', 'b', 200]] | 3 | complete | ok | none | True | True | 6458 | PASS | -
claude | 2.1.346 | direct | timeout | True | unreachable | b | b:200 | [[2, 'aux', 'b', 200], [2, 'main', 'b', 200], [2, 'aux', 'b', 200]] | 3 | complete | timeout | none | True | True | 6986 | PASS | -
claude | 2.1.346 | direct | recovered | False | logged-in | b | b:200,b:200 | [[3, 'aux', 'b', 200], [3, 'main', 'b', 200], [3, 'aux', 'b', 200], [4, 'aux', 'b', 200], [4, 'main', 'b', 200], [4, 'aux', 'b', 200]] | 6 | complete | ok | none | True | True | 13041 | PASS | -
claude | 2.1.346 | route | healthy | True | logged-in | b | b:200 | [[1, 'aux', 'b', 200], [1, 'main', 'b', 200], [1, 'aux', 'b', 200]] | 3 | complete | ok | none | True | True | 6682 | PASS | -
claude | 2.1.346 | route | timeout | True | unreachable | b | b:200 | [[2, 'aux', 'b', 200], [2, 'main', 'b', 200], [2, 'aux', 'b', 200]] | 3 | complete | timeout | none | True | True | 6985 | PASS | -
claude | 2.1.346 | route | recovered | False | logged-in | b | b:200,b:200 | [[3, 'aux', 'b', 200], [3, 'main', 'b', 200], [3, 'aux', 'b', 200], [4, 'aux', 'b', 200], [4, 'main', 'b', 200], [4, 'aux', 'b', 200]] | 6 | complete | ok | none | True | True | 12968 | PASS | -
codex | 0.177.4 | direct | healthy | True | logged-in | b | b:200 | [[1, 'main', 'b', 200], [1, 'aux', 'b', 200]] | 2 | complete | ok | none | True | True | 6359 | PASS | -
codex | 0.177.4 | direct | timeout | True | unreachable | b | b:200 | [[2, 'main', 'b', 200], [2, 'aux', 'b', 200]] | 2 | complete | timeout | none | True | True | 6799 | PASS | -
codex | 0.177.4 | direct | recovered | False | logged-in | b | b:200,b:200 | [[3, 'main', 'b', 200], [3, 'aux', 'b', 200], [4, 'main', 'b', 200], [4, 'aux', 'b', 200]] | 4 | complete | ok | none | True | True | 12674 | PASS | -
codex | 0.177.4 | route | healthy | True | logged-in | b | b:200 | [[1, 'main', 'b', 200], [1, 'aux', 'b', 200]] | 2 | complete | ok | none | True | True | 6344 | PASS | -
codex | 0.177.4 | route | timeout | True | unreachable | b | b:200 | [[2, 'main', 'b', 200], [2, 'aux', 'b', 200]] | 2 | complete | timeout | none | True | True | 6808 | PASS | -
codex | 0.177.4 | route | recovered | False | logged-in | b | b:200,b:200 | [[3, 'main', 'b', 200], [3, 'aux', 'b', 200], [4, 'main', 'b', 200], [4, 'aux', 'b', 200]] | 4 | complete | ok | none | True | True | 12732 | PASS | -
