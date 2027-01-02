set -euo pipefail
unset UV_SYSTEM_PYTHON
cd /content/xs-l4
which uv || python -m pip -q install uv
export UV_HTTP_TIMEOUT=160
uv venv --python 3.12 env
source env/bin/activate
if python -c 'import platform,sys;sys.exit(0 if tuple(map(int,platform.libc_ver()[1].split(".")))>=(2,38) else 1)';then
 uv pip install 'faster-drama3==0.1.0' >install.log 2>&1
else
 curl -fsSL 'https://files.pythonhosted.org/packages/59/b9/f33edae016208007755dd6836aeac994076d013b960bc4605fcdfc54e4f7/faster_drama3-0.1.0-py3-none-manylinux_2_38_x86_64.whl' -o wheel.zip
 echo 'a715d85c6e6ad445a718e1dd5764105ff69b109dc09e063b12dfab699c97ba70  wheel.zip'|sha256sum -c -
 uv pip install nvidia-cublas-cu12==12.8.4.1 nvidia-cuda-runtime-cu12==12.8.90 >install.log 2>&1
 folder=$(python -c 'import site;print(site.getsitepackages()[0])')
 unzip -qo wheel.zip -d "$folder"
 ln -sf /usr/lib/x86_64-linux-gnu/libgomp.so.1 "$folder/faster_drama3.libs/libgomp-c59c2608.so.1.0.0"
 printf '#!/bin/bash\nexec /content/xs-l4/env/bin/python -m faster_drama3 "$@"\n' >env/bin/fd3
 chmod +x env/bin/fd3
fi
echo XS_INSTALLED
fd3 model pull >dl.log 2>&1
