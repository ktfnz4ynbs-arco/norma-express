"""Test (senza rete) della lettura degli estremi e dei segnali di orientamento."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import giurisprudenza as g


def test_estremi_forme_comuni():
    e = g.leggi_estremi("Cass. civ. Sez. Un., n. 500/1999")
    assert e["sezioni_unite"] and e["numero"] == "500" and e["anno"] == "1999" and e["organo"].startswith("Cass")
    e = g.leggi_estremi("Cass. pen., Sez. IV, n. 1234/2015")
    assert e["sezione"] == "IV" and not e["sezioni_unite"] and e["numero"] == "1234" and e["anno"] == "2015"
    e = g.leggi_estremi("Cass. civ. n. 7/2020")
    assert (e["numero"], e["anno"]) == ("7", "2020")


def test_estremi_non_riconosciuti_restano_vuoti():
    e = g.leggi_estremi("sentenza senza estremi")
    assert e["numero"] == "" and e["anno"] == "" and e["organo"] == "" and not e["sezioni_unite"]


def test_segnali_contano_e_non_giudicano():
    mass = [
        {"ref": "Cass. civ. Sez. Un., n. 500/1999", "text": "Il danno ingiusto ..."},
        {"ref": "Cass. civ. n. 100/2010", "text": "Secondo l'orientamento ormai consolidato, la colpa ..."},
        {"ref": "Cass. civ. n. 200/2015", "text": "In tema di nesso, costante giurisprudenza ..."},
    ]
    s = g.segnali(mass)
    assert s["n"] == 3 and s["su_sezioni_unite"] == 1 and s["anni"] == [1999, 2015]
    assert len(s["formule"]) == 2 and s["continuita_osservata"] is True
    assert "non un giudizio" in g.descrizione(s)


def test_contrasto_non_resta_nascosto():
    s = g.segnali([{"ref": "Cass. civ. n. 1/2011", "text": "orientamento consolidato ... ma sussiste un contrasto giurisprudenziale"}])
    assert s["formule"] and s["contrasto"]
    assert "contrasto" in g.descrizione(s)
    assert s["continuita_osservata"] is False        # una sola pronuncia: nessuna continuita' dimostrata


def test_vuoto():
    assert g.descrizione(g.segnali([])) == ""
