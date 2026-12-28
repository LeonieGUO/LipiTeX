"""Compatibility shim so legacy pip (<21.3) supports `pip install -e .`."""

from setuptools import find_packages, setup

setup(
    name="lipitex",
    version="0.5.0",
    description=(
        "Multilingual philological & linguistic LaTeX suite "
        "(Sanskrit, Tibetan, Tangut, Chinese, IPA, German, English, Russian) with CLI & Studio."
    ),
    package_dir={"": "src"},
    packages=find_packages(where="src"),
    package_data={"lipitex": ["hmst_rules.json", "hmst_lexicon.json", "studio_ui.html", "vendor/pdfjs/*", "vendor/cm6/*"]},
    python_requires=">=3.9",
    entry_points={
        "console_scripts": [
            "lipitex=lipitex.cli:main",
        ],
    },
)
