# Dependency updates

Update frontend dependencies with `npm update` from `frontend/`, then run `npm audit` and `npm run build`. Review the lockfile diff before keeping it.

Update backend packages in the project virtual environment with `python -m pip install -U -r requirements.txt`, then refresh pinned versions in `requirements.txt` and run `python -m pytest -q` from `backend/`.
