from pathlib import Path
import os
import sys

from rustfy.setuptools import RustfyBuildExt, extensions_for
from setuptools import setup


sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from rustfy_build_demo import kernels


functions = (kernels.total_energy, kernels.count_vowels, kernels.count_words)
extensions = [] if os.environ.get("RUSTFY_DEMO_PURE") == "1" else extensions_for(*functions)
setup(ext_modules=extensions, cmdclass={"build_ext": RustfyBuildExt})
