# Forge's card scripts

`forge_cards.json.gz`, in an app packed with `pack.py --public`, holds the card scripts of
[Forge](https://github.com/Card-Forge/forge), from its folder `forge-gui/res/cardsfolder`. They are the work of Forge's
authors, under the GNU General Public License, version 3: see `COPYING`.

They were changed in one way. `fetch_scripts` in `src/mtg_data/sim/forge.py` split each script into its fields and put them
all in one JSON file. Under `revision` that file says which version of Forge they're from, and the originals are in Forge's own
repository. None of the scripts are in this repository.
