import requests
import config
if __name__=='__main__':
    target=config.YOLO_MODEL_PATH
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        url='https://huggingface.co/unileon-robotics/YOLO11-ONNX/resolve/main/yolo11n.onnx'
        with requests.get(url,stream=True,timeout=120) as response:
            response.raise_for_status()
            temporary=target.with_suffix('.download')
            with temporary.open('wb') as output:
                for chunk in response.iter_content(1024*1024): output.write(chunk)
            temporary.replace(target)
    print(target)
