namespace ControlPlane.Host.Endpoints;

/// <summary>
/// The fields a create/update body may carry (the route layer's
/// whitelist). <c>id</c>, <c>created</c> and <c>updated</c> are
/// store-owned and never accepted from a request body.
/// </summary>
internal static class WorkspaceBody
{
    public static readonly string[] AllFields =
    [
        "name",
        "workspace_directory",
        "data_dir",
        "worktree_root",
        "dist_dir",
        "launch_command",
        "port",
    ];
}
