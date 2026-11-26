import os.path

from tqdm import tqdm

class UploadProgressCallback:
    def __init__(self, path_obj):
        self._filename = os.path.basename(path_obj)
        self._filesize = os.path.getsize(path_obj)
        self._progress_bar = tqdm(
            total=self._filesize,
            unit='B',
            unit_scale=True,
            desc=self._filename
        )

    def __call__(self, bytes_transferred):
        self._progress_bar.update(bytes_transferred)

    def close(self):
        self._progress_bar.close()