"""check_*.py の中に書かれたテストを、unittest discover (test_*.py) で実行できるようにする。"""

import unittest

from check_deprecated_runtimes import DeprecatedRuntimeTest
from check_oidc_aws_deploy import OidcAwsDeployTest

__all__ = ["DeprecatedRuntimeTest", "OidcAwsDeployTest"]


if __name__ == "__main__":
    unittest.main()
