const int MAX_BONES = 64;

layout(std140) uniform Bones {
    mat4 uBones[MAX_BONES];
};
