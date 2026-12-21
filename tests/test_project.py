import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pymupdf as pdf

import engine
import project
import recognition


class ProjectTests(unittest.TestCase):
    def test_project_and_checksum(self):
        with tempfile.TemporaryDirectory() as loc:
            root = Path(loc)
            source, result = root/"a.pdf", root/"b.pdf"
            with pdf.open() as doc:
                doc.new_page()
                doc.save(source)
                doc[0].insert_text((20,20), "test")
                doc.save(result)
            work = root/"work"
            work.mkdir()
            identity = [project.digest(source), "en", 2000, [0]]
            (work/"identity.json").write_text(json.dumps(identity))
            boxes = [dict(box=[15,15,70,50], source="hello", translation="Привіт")]
            engine.save_page(work/"0.json", (1100,2000), boxes)
            path = project.save(work, source, result, "comic", "Серія A")
            out = root/"fresh"
            out.mkdir()
            self.assertEqual(project.restore(path, out, lambda _: None),
                             (source, result, "en", 2000, [0], "comic", 1, 0))
            self.assertEqual(engine.load_page(out/"0.json")[1], boxes)
            self.assertEqual((out / "series.txt").read_text("utf-8"), "Серія A")
            self.assertNotEqual(path, project.save(work, source, result, "comic"))
            result.write_bytes(source.read_bytes())
            with self.assertRaises(ValueError):
                project.restore(path, out, lambda _: result)

    def test_staggered_bubbles_but_not_ordinary_word_spaces(self):
        ink = np.zeros((160,220),dtype=np.uint8)
        ink[60:150,10:95] = 255
        ink[5:80,125:215] = 255
        boxes = recognition._separate_columns(([10,20,230,180], .9, ink, ink))
        self.assertEqual(len(boxes),2)
        for (x,y,r,d), _, mask, rows in boxes:
            self.assertEqual(mask.shape, (d-y,r-x))
            self.assertEqual(rows.shape,mask.shape)
        ink[5:150,10:95] = 255
        ink[5:150,125:215] = 255
        self.assertEqual(len(recognition._separate_columns(([10,20,230,180], .9, ink, ink))),1)
