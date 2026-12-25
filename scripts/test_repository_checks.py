"""check_*.py に書かれた単体テストを、unittest の discover で見つかるようにする。

    python3 -m unittest discover -s scripts -p 'test_*.py'
"""

import unittest

from check_az104_monitor_backup_lab import MonitorBackupLabTest
from check_az900_policy_governance_lab import PolicyGovernanceLabTest
from check_deprecated_runtimes import DeprecatedRuntimeTest, RepositoryStateTest

__all__ = ["DeprecatedRuntimeTest", "MonitorBackupLabTest", "PolicyGovernanceLabTest", "RepositoryStateTest"]

if __name__ == "__main__":
    unittest.main()
