import ledger


def test_package_imports_with_version():
    assert ledger.__version__ == "0.1.0"
