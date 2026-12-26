"""Embedding models of the Topics tab: offline detection, controlled downloads, deletion
and the model manager dialog (no network access, the Hugging Face cache is a temp folder). """

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from huggingface_hub import HFCacheInfo, constants

import qualcoder.topic_model as tm

MINILM_REPO = "sentence-transformers/" + tm.DEFAULT_MODEL
REVISION = "a" * 40


def make_complete_model(folder, weights="model.safetensors"):
    os.makedirs(folder, exist_ok=True)
    for name in ("config.json", "modules.json", weights):
        open(os.path.join(folder, name), "w").close()


def hub_snapshot(cache, repo_id):
    """Snapshot folder of a repository in a Hugging Face cache, creating refs/main. """

    root = os.path.join(cache, "models--" + repo_id.replace("/", "--"))
    os.makedirs(os.path.join(root, "refs"), exist_ok=True)
    with open(os.path.join(root, "refs", "main"), "w") as ref:
        ref.write(REVISION)
    return os.path.join(root, "snapshots", REVISION)


class FakeHub:
    """Stands in for huggingface_hub.hf_hub_download: writes the file and reports progress. """

    def __init__(self, cache):
        self.cache = cache
        self.downloaded = []
        self.local_dirs = []

    def hf_hub_download(self, repo_id, filename, local_dir=None, tqdm_class=None):
        self.fast_transfer = not constants.HF_HUB_DISABLE_XET
        if tqdm_class is not None:
            bar = tqdm_class(total=10)
            for _ in range(10):
                bar.update(1)
            bar.close()
        folder = local_dir or hub_snapshot(self.cache, repo_id)
        path = os.path.join(folder, filename)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        self.downloaded.append(filename)
        self.local_dirs.append(local_dir)
        return path


class TempFolders(unittest.TestCase):
    """QualCoder's AI folder and the Hugging Face cache in a temp folder. """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ai_folder = os.path.join(self.tmp.name, "sentence_transformers")
        self.cache = os.path.join(self.tmp.name, "hub")
        self.patches = [patch.object(tm, "AI_MODELS_FOLDER", self.ai_folder),
                        patch.object(constants, "HF_HUB_CACHE", self.cache)]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in self.patches:
            patcher.stop()
        self.tmp.cleanup()


class TestModelRegistry(TempFolders):

    def test_registry_has_size_and_use(self):
        names = [model["name"] for model in tm.embedding_models()]
        self.assertEqual(names, [tm.DEFAULT_MODEL, tm.AI_MODEL])
        for model in tm.embedding_models():
            self.assertTrue(model["size"])
            self.assertTrue(model["description"])

    def test_model_folders(self):
        # the light model goes where sentence-transformers keeps its downloads
        self.assertEqual(tm.model_folder(tm.DEFAULT_MODEL),
                         os.path.join(self.cache, "models--sentence-transformers--" + tm.DEFAULT_MODEL))
        # e5 stays in the same folder as QualCoder's AI features
        self.assertEqual(tm.model_folder(tm.AI_MODEL), os.path.join(self.ai_folder, "intfloat_multilingual-e5-large"))


class TestLocalModelPath(TempFolders):

    def test_missing(self):
        self.assertIsNone(tm.local_model_path(tm.DEFAULT_MODEL))
        self.assertEqual(tm.model_storage_folder(tm.DEFAULT_MODEL), tm.model_folder(tm.DEFAULT_MODEL))

    def test_older_qualcoder_folder(self):
        legacy = os.path.join(self.ai_folder, "sentence-transformers_" + tm.DEFAULT_MODEL)
        make_complete_model(legacy)
        self.assertEqual(tm.local_model_path(tm.DEFAULT_MODEL), legacy)
        self.assertEqual(tm.model_storage_folder(tm.DEFAULT_MODEL), legacy)

    def test_huggingface_cache(self):
        snapshot = hub_snapshot(self.cache, MINILM_REPO)
        os.makedirs(snapshot)
        self.assertIsNone(tm.local_model_path(tm.DEFAULT_MODEL))  # incomplete
        make_complete_model(snapshot)
        self.assertEqual(tm.local_model_path(tm.DEFAULT_MODEL), snapshot)
        self.assertEqual(tm.model_storage_folder(tm.DEFAULT_MODEL), tm.model_folder(tm.DEFAULT_MODEL))


class TestModelFiles(unittest.TestCase):

    def test_e5_uses_ai_file_list(self):
        self.assertEqual(tm.model_files_to_download(tm.AI_MODEL), tm.E5_MODEL_FILES)

    def test_only_files_needed_to_run(self):
        repository = ["1_Pooling/config.json", "config.json", "modules.json", "model.safetensors",
                      "pytorch_model.bin", "tf_model.h5", "tokenizer.json", "onnx/model.onnx",
                      "openvino/openvino_model.bin", "rust_model.ot"]
        with patch("huggingface_hub.list_repo_files", return_value=repository):
            files = tm.model_files_to_download(tm.DEFAULT_MODEL)
        self.assertEqual(files, ["1_Pooling/config.json", "config.json", "modules.json", "model.safetensors",
                                 "tokenizer.json"])


class TestDownloadModel(TempFolders):

    def test_e5_into_ai_folder_with_progress(self):
        hub = FakeHub(self.cache)
        progress = []
        files = ["1_Pooling/config.json", "config.json", "modules.json", "pytorch_model.bin"]
        folder = tm.model_folder(tm.AI_MODEL)
        os.makedirs(folder)
        open(os.path.join(folder, "config.json"), "w").close()  # left by an earlier download
        with patch.object(tm, "model_files_to_download", return_value=files), \
                patch("huggingface_hub.hf_hub_download", hub.hf_hub_download):
            self.assertEqual(tm.download_model(tm.AI_MODEL, progress=lambda *a: progress.append(a)), folder)
        self.assertEqual(hub.downloaded, ["1_Pooling/config.json", "modules.json", "pytorch_model.bin"])
        self.assertEqual(set(hub.local_dirs), {folder})
        self.assertIn(("pytorch_model.bin", 4, 4, 50), progress)
        self.assertEqual(progress[-1], ("pytorch_model.bin", 4, 4, 100))

    def test_light_model_into_huggingface_cache(self):
        hub = FakeHub(self.cache)
        files = ["config.json", "modules.json", "model.safetensors"]
        snapshot = hub_snapshot(self.cache, MINILM_REPO)
        make_complete_model(snapshot)
        os.remove(os.path.join(snapshot, "model.safetensors"))  # interrupted download
        with patch.object(tm, "model_files_to_download", return_value=files), \
                patch("huggingface_hub.hf_hub_download", hub.hf_hub_download):
            self.assertEqual(tm.download_model(tm.DEFAULT_MODEL), snapshot)
        self.assertEqual(hub.downloaded, ["model.safetensors"])
        self.assertEqual(hub.local_dirs, [None])

    def test_cancel_during_a_file(self):
        hub = FakeHub(self.cache)
        calls = {"n": 0}

        def is_cancelled():
            calls["n"] += 1
            return calls["n"] > 3  # stops in the middle of the first file

        with patch.object(tm, "model_files_to_download", return_value=["config.json", "modules.json"]), \
                patch("huggingface_hub.hf_hub_download", hub.hf_hub_download):
            with self.assertRaises(tm.DownloadCancelled):
                tm.download_model(tm.AI_MODEL, is_cancelled=is_cancelled)
        self.assertIsNone(tm.local_model_path(tm.AI_MODEL))
        self.assertEqual(hub.downloaded, [])
        # regression: the fast transfer of Hugging Face goes on after a cancel, so it is not used
        self.assertFalse(hub.fast_transfer)
        self.assertFalse(constants.HF_HUB_DISABLE_XET)  # as it was before the download


class TestDeleteModel(TempFolders):

    def test_delete_from_huggingface_cache(self):
        make_complete_model(hub_snapshot(self.cache, MINILM_REPO))
        other = hub_snapshot(self.cache, "org/other-model")
        make_complete_model(other)
        self.assertEqual(tm.delete_model(tm.DEFAULT_MODEL), tm.model_folder(tm.DEFAULT_MODEL))
        self.assertFalse(os.path.exists(tm.model_folder(tm.DEFAULT_MODEL)))
        self.assertTrue(os.path.isdir(other))  # the rest of the cache is untouched

    @unittest.skipIf(os.name == "nt", "links need special permissions on Windows")
    def test_files_kept_outside_the_model_folder(self):
        # regression: 0 MB were shown, and the weights stayed on the disk after deleting the model
        from qualcoder.embedding_models import folder_size_text
        folder = tm.model_folder(tm.DEFAULT_MODEL)
        snapshot = hub_snapshot(self.cache, MINILM_REPO)
        make_complete_model(snapshot)
        shared = os.path.join(self.cache, "blobs", "ab", "abcd")
        blob = os.path.join(folder, "blobs", "etag")
        for path in (shared, blob):
            os.makedirs(os.path.dirname(path))
        with open(shared, "wb") as file_:
            file_.write(b"0" * 3_000_000)
        os.symlink(shared, blob)
        os.remove(os.path.join(snapshot, "model.safetensors"))
        os.symlink(blob, os.path.join(snapshot, "model.safetensors"))
        self.assertEqual(folder_size_text(folder), "3 MB")
        with patch.object(HFCacheInfo, "delete_revisions", autospec=True,
                          side_effect=HFCacheInfo.delete_revisions) as delete_revisions:
            tm.delete_model(tm.DEFAULT_MODEL)
        cache, revision = delete_revisions.call_args.args  # huggingface_hub knows which shared files are free
        self.assertEqual(([repo.repo_id for repo in cache.repos], revision), ([MINILM_REPO], REVISION))
        self.assertFalse(os.path.exists(folder))

    def test_delete_from_ai_folder(self):
        make_complete_model(tm.model_folder(tm.AI_MODEL), "pytorch_model.bin")
        tm.delete_model(tm.AI_MODEL)
        self.assertFalse(os.path.exists(tm.model_folder(tm.AI_MODEL)))
        self.assertTrue(os.path.isdir(self.ai_folder))

    def test_refuses_folders_that_are_not_models(self):
        with patch.object(tm, "model_storage_folder", return_value=self.tmp.name):
            with self.assertRaises(ValueError):
                tm.delete_model(tm.DEFAULT_MODEL)
        self.assertTrue(os.path.isdir(self.tmp.name))


class TestModelManagerDialog(TempFolders):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6 import QtWidgets
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

    def setUp(self):
        super().setUp()
        from types import SimpleNamespace
        import qualcoder.embedding_models as dem
        self.dem = dem
        self.app = SimpleNamespace(settings={"fontsize": 10, "font": "Noto Sans", "ai_enable": "False"})

    def answer(self, button):
        from PyQt6 import QtWidgets
        return patch.object(QtWidgets.QMessageBox, "question", return_value=button)

    def test_lists_models_with_status_and_location(self):
        from PyQt6 import QtWidgets
        make_complete_model(tm.model_folder(tm.AI_MODEL), "pytorch_model.bin")
        os.makedirs(hub_snapshot(self.cache, MINILM_REPO))  # interrupted download
        dialog = self.dem.DialogEmbeddingModels(self.app, tm.AI_MODEL)
        table = dialog.ui.tableWidget_models
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual([m["status"] for m in dialog.models], ["incomplete", "downloaded"])
        self.assertEqual(table.currentRow(), 1)
        self.assertFalse(dialog.ui.pushButton_download.isEnabled())  # already downloaded
        self.assertTrue(dialog.ui.pushButton_delete.isEnabled())
        self.assertIn(tm.model_folder(tm.AI_MODEL), dialog.ui.label_folder.text())
        table.selectRow(0)
        self.assertTrue(dialog.ui.pushButton_download.isEnabled())
        self.assertTrue(dialog.ui.pushButton_delete.isEnabled())  # an incomplete download can be removed
        self.assertIn(self.cache, dialog.ui.label_folder.text())
        self.assertTrue(table.item(0, 3).text())
        with self.answer(QtWidgets.QMessageBox.StandardButton.Yes):
            dialog._delete_selected_model()
        self.assertEqual(dialog.models[0]["status"], "missing")
        self.assertFalse(dialog.ui.pushButton_delete.isEnabled())

    def test_open_folder_of_a_missing_model(self):
        os.makedirs(self.cache)
        dialog = self.dem.DialogEmbeddingModels(self.app, tm.DEFAULT_MODEL)
        with patch.object(self.dem.QtGui.QDesktopServices, "openUrl") as open_url:
            dialog._open_model_folder()
        self.assertEqual(open_url.call_args.args[0].toLocalFile(), self.cache)

    def test_download_from_dialog(self):
        from PyQt6 import QtWidgets

        def fake_download(name, progress=None, is_cancelled=None):
            progress("model.safetensors", 1, 1, 50)
            make_complete_model(hub_snapshot(self.cache, MINILM_REPO))
            return tm.local_model_path(name)

        dialog = self.dem.DialogEmbeddingModels(self.app, tm.DEFAULT_MODEL)
        with patch.object(self.dem, "download_model", fake_download), \
                self.answer(QtWidgets.QMessageBox.StandardButton.Yes):
            dialog._download_selected_model()
        self.assertEqual(dialog.models[0]["status"], "downloaded")
        self.assertFalse(dialog.ui.pushButton_download.isEnabled())
        self.assertEqual(dialog.ui.tableWidget_models.currentRow(), 0)

    def test_declined_actions_do_nothing(self):
        from PyQt6 import QtWidgets
        make_complete_model(tm.model_folder(tm.AI_MODEL), "pytorch_model.bin")
        dialog = self.dem.DialogEmbeddingModels(self.app, tm.DEFAULT_MODEL)
        with patch.object(self.dem, "download_model") as download, \
                self.answer(QtWidgets.QMessageBox.StandardButton.No):
            dialog._download_selected_model()
            dialog.ui.tableWidget_models.selectRow(1)
            dialog._delete_selected_model()
        download.assert_not_called()
        self.assertIsNotNone(tm.local_model_path(tm.AI_MODEL))

    def test_ai_model_not_deleted_while_ai_is_on(self):
        from PyQt6 import QtWidgets
        make_complete_model(tm.model_folder(tm.AI_MODEL), "pytorch_model.bin")
        self.app.settings["ai_enable"] = "True"
        dialog = self.dem.DialogEmbeddingModels(self.app, tm.AI_MODEL)
        with patch.object(self.dem, "Message") as message, \
                self.answer(QtWidgets.QMessageBox.StandardButton.Yes) as question:
            dialog._delete_selected_model()
        question.assert_not_called()
        self.assertEqual(message.call_args.args[1], "Model in use")
        self.assertIsNotNone(tm.local_model_path(tm.AI_MODEL))


if __name__ == "__main__":
    unittest.main()
