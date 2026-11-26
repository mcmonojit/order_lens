import os.path
from pathlib import Path

from resources import config
from src.utils.progress_bar.progress_compute import UploadProgressCallback
from src.utils.s3.s3_client import S3ClientManager

# use a raw string 'r' so backslashes don't cause errors
# DATA_DIR = Path(r"E:\PyCharmProjects\order_lens\data")
DATA_DIR = Path(config.local_data_directory)

s3_client_provider = S3ClientManager()
s3_client = s3_client_provider.get_client()
bucket_name = config.S3_BUCKET_NAME
s3_base_path = config.S3_BASE_PATH

for csv_file in DATA_DIR.glob("*.csv"):
    folder_name = csv_file.stem  #filename without .csv extension
    file_name = csv_file.name  #full filename including extension
    # file_size = os.path.getsize(csv_file) #csv_file is a path object of each file

    s3_key = f"{s3_base_path}/{folder_name}/{file_name}"

    progress_bar_callback = UploadProgressCallback(str(csv_file)) #new instance created per file

    try:
        s3_client.upload_file(
            Filename = str(csv_file),
            Bucket = bucket_name,
            Key = s3_key,
            Callback = progress_bar_callback  #boto3 calls progress_bar_callback.__call__() per chunk
        )
    finally:
        progress_bar_callback.close()

    #replace with logger later
    print(f"{file_name} upload completed...")

print(f"All files upload")